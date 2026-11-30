package telegram

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"image"
	_ "image/gif"
	_ "image/jpeg"
	_ "image/png"
	"mime"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"codex-persona-router/internal/adapters"
	"codex-persona-router/internal/model"
)

const (
	defaultMaxDownload = int64(20 << 20)
	defaultMaxPixels   = int64(40_000_000)
)

type AdapterConfig struct {
	Persona, Account string
	PollTimeout      int
	PollBackoffMin   time.Duration
	PollBackoffMax   time.Duration
	AlbumSettle      time.Duration
	MaxDownloadBytes int64
	MaxImagePixels   int64
	AllowedDocuments map[string]bool
}

type Adapter struct {
	cfg        AdapterConfig
	api        HTTPClient
	auth       Authorizer
	accept     Acceptor
	checkpoint Checkpoint
	media      MediaStore
	now        func() time.Time

	mu       sync.Mutex
	next     int64
	started  bool
	observed map[int64]bool
	done     map[int64]bool
	albums   map[string]*album
	pending  map[int64]wireUpdate
}

type album struct {
	first, latest int64
	route         Route
	binding       Binding
	messages      []message
	updateIDs     []int64
	updated       time.Time
}

func NewAdapter(cfg AdapterConfig, api HTTPClient, auth Authorizer, accept Acceptor, checkpoint Checkpoint, media MediaStore) (*Adapter, error) {
	if cfg.Persona == "" || cfg.Account == "" || auth == nil || accept == nil || checkpoint == nil {
		return nil, fmt.Errorf("incomplete telegram adapter configuration")
	}
	if cfg.AlbumSettle <= 0 {
		cfg.AlbumSettle = 750 * time.Millisecond
	}
	if cfg.PollBackoffMin <= 0 {
		cfg.PollBackoffMin = 250 * time.Millisecond
	}
	if cfg.PollBackoffMax <= 0 {
		cfg.PollBackoffMax = 30 * time.Second
	}
	if cfg.PollBackoffMax < cfg.PollBackoffMin {
		return nil, fmt.Errorf("invalid telegram poll backoff")
	}
	if cfg.MaxDownloadBytes <= 0 {
		cfg.MaxDownloadBytes = defaultMaxDownload
	}
	if cfg.MaxImagePixels <= 0 {
		cfg.MaxImagePixels = defaultMaxPixels
	}
	return &Adapter{cfg: cfg, api: api, auth: auth, accept: accept, checkpoint: checkpoint, media: media, now: time.Now, observed: map[int64]bool{}, done: map[int64]bool{}, albums: map[string]*album{}, pending: map[int64]wireUpdate{}}, nil
}

func (a *Adapter) Run(ctx context.Context) error {
	backoff := a.cfg.PollBackoffMin
	for {
		if err := a.PollOnce(ctx); err != nil {
			if ctx.Err() != nil {
				return ctx.Err()
			}
			timer := time.NewTimer(backoff)
			select {
			case <-ctx.Done():
				timer.Stop()
				return ctx.Err()
			case <-timer.C:
			}
			backoff *= 2
			if backoff > a.cfg.PollBackoffMax {
				backoff = a.cfg.PollBackoffMax
			}
			continue
		}
		backoff = a.cfg.PollBackoffMin
		select {
		case <-ctx.Done():
			return ctx.Err()
		default:
		}
	}
}

func (a *Adapter) PollOnce(ctx context.Context) error {
	a.mu.Lock()
	defer a.mu.Unlock()
	if !a.started {
		next, err := a.checkpoint.Load(ctx)
		if err != nil {
			return err
		}
		a.next, a.started = next, true
	}
	updates, err := a.api.GetUpdates(ctx, a.next, a.cfg.PollTimeout)
	if err != nil {
		return err
	}
	sort.Slice(updates, func(i, j int) bool { return updates[i].UpdateID < updates[j].UpdateID })
	for _, u := range updates {
		if u.UpdateID < a.next {
			continue
		}
		a.observed[u.UpdateID] = true
		if a.done[u.UpdateID] {
			continue
		}
		a.pending[u.UpdateID] = u
	}
	if err := a.drainPending(ctx, false); err != nil {
		return err
	}
	return a.advance(ctx)
}

// Flush forces pending albums through the same durable Accept boundary. It is
// intended for graceful adapter shutdown and deterministic tests.
func (a *Adapter) Flush(ctx context.Context) error {
	a.mu.Lock()
	defer a.mu.Unlock()
	if err := a.drainPending(ctx, true); err != nil {
		return err
	}
	return a.advance(ctx)
}

func (a *Adapter) drainPending(ctx context.Context, force bool) error {
	for {
		before := len(a.albums)
		if err := a.flushAlbums(ctx, false); err != nil {
			return err
		}
		if before != len(a.albums) {
			continue
		}
		id, update, found := a.nextAllowedPending()
		if found {
			delete(a.pending, id)
			if err := a.consume(ctx, update); err != nil {
				if errors.Is(err, ErrUnauthorized) || errors.Is(err, ErrMalformed) || errors.Is(err, ErrUnsupported) || errors.Is(err, ErrTooLarge) {
					a.done[id] = true
					continue
				}
				a.pending[id] = update
				return err
			}
			continue
		}
		if force && len(a.albums) > 0 {
			if err := a.flushAlbums(ctx, true); err != nil {
				return err
			}
			continue
		}
		return nil
	}
}

func (a *Adapter) nextAllowedPending() (int64, wireUpdate, bool) {
	var firstID int64 = -1
	var firstKey string
	for key, group := range a.albums {
		if firstID < 0 || group.first < firstID {
			firstID, firstKey = group.first, key
		}
	}
	var selected int64 = -1
	var result wireUpdate
	for id, update := range a.pending {
		allowed := firstID < 0 || pendingAlbumKey(update) == firstKey
		if allowed && (selected < 0 || id < selected) {
			selected, result = id, update
		}
	}
	return selected, result, selected >= 0
}

func pendingAlbumKey(update wireUpdate) string {
	var envelope struct {
		MessageThreadID int64  `json:"message_thread_id"`
		MediaGroupID    string `json:"media_group_id"`
		Chat            *chat  `json:"chat"`
	}
	if json.Unmarshal(update.Message, &envelope) != nil || envelope.Chat == nil || envelope.MediaGroupID == "" {
		return ""
	}
	return strconv.FormatInt(envelope.Chat.ID, 10) + "\x00" + intString(envelope.MessageThreadID) + "\x00" + envelope.MediaGroupID
}

func (a *Adapter) consume(ctx context.Context, u wireUpdate) error {
	if u.UpdateID < 0 || len(u.Message) == 0 {
		return ErrMalformed
	}
	var rm routeMessage
	if json.Unmarshal(u.Message, &rm) != nil || rm.From == nil || rm.Chat == nil || rm.MessageID <= 0 {
		return ErrMalformed
	}
	route := Route{
		Account:      a.cfg.Account,
		User:         strconv.FormatInt(rm.From.ID, 10),
		Conversation: strconv.FormatInt(rm.Chat.ID, 10),
		Topic:        intString(rm.MessageThreadID),
	}
	binding, err := a.auth.Authorize(ctx, route)
	if err != nil {
		return err
	}
	if binding.Persona != a.cfg.Persona || binding.Owner == "" {
		return ErrUnauthorized
	}
	var m message
	if json.Unmarshal(u.Message, &m) != nil {
		return ErrMalformed
	}
	if m.MediaGroupID != "" {
		key := route.Conversation + "\x00" + route.Topic + "\x00" + m.MediaGroupID
		g := a.albums[key]
		if g == nil {
			g = &album{first: u.UpdateID, route: route, binding: binding}
			a.albums[key] = g
		}
		if g.route != route || g.binding != binding {
			return ErrMalformed
		}
		for _, id := range g.updateIDs {
			if id == u.UpdateID {
				return nil
			}
		}
		g.latest = u.UpdateID
		g.messages = append(g.messages, m)
		g.updateIDs = append(g.updateIDs, u.UpdateID)
		g.updated = a.now()
		return nil
	}
	if err := a.acceptMessage(ctx, u.UpdateID, route, binding, []message{m}, "message"); err != nil {
		return err
	}
	a.done[u.UpdateID] = true
	return nil
}

func (a *Adapter) flushAlbums(ctx context.Context, force bool) error {
	now := a.now()
	for len(a.albums) > 0 {
		var firstKey string
		var firstGroup *album
		for key, group := range a.albums {
			if firstGroup == nil || group.first < firstGroup.first {
				firstKey, firstGroup = key, group
			}
		}
		if !force && now.Sub(firstGroup.updated) < a.cfg.AlbumSettle {
			return nil
		}
		if err := a.acceptMessage(ctx, firstGroup.first, firstGroup.route, firstGroup.binding, firstGroup.messages, "album"); err != nil {
			if errors.Is(err, model.ErrDuplicate) {
				// The durable router accepted it before a prior checkpoint failed.
			} else {
				return err
			}
		}
		for _, id := range firstGroup.updateIDs {
			a.done[id] = true
		}
		delete(a.albums, firstKey)
	}
	return nil
}

func (a *Adapter) acceptMessage(ctx context.Context, eventID int64, route Route, binding Binding, messages []message, kind string) error {
	var textParts []string
	var files []string
	for _, m := range messages {
		if s := strings.TrimSpace(firstNonempty(m.Text, m.Caption)); s != "" {
			textParts = append(textParts, s)
		}
		atts, err := a.attachments(m)
		if err != nil {
			return err
		}
		for _, att := range atts {
			ref, err := a.fetch(ctx, att)
			if err != nil {
				return err
			}
			files = append(files, ref)
		}
	}
	if len(textParts) == 0 && len(files) == 0 {
		return ErrUnsupported
	}
	text := strings.Join(textParts, "\n")
	if text == "" && len(files) > 0 {
		text = "用户发送了图片。"
	}
	target, _ := json.Marshal(deliveryTarget{ChatID: route.Conversation, Thread: route.Topic, ReplyTo: messages[0].MessageID})
	event := adapters.Event{
		Persona: binding.Persona, Platform: "telegram", EventKey: "telegram:" + kind + ":" + strconv.FormatInt(eventID, 10),
		Account: route.Account, Conversation: route.Conversation, Topic: route.Topic, Owner: binding.Owner, Text: text,
	}
	in, err := adapters.Normalize(adapters.Policy{Persona: a.cfg.Persona, Owner: binding.Owner, AllowedPlatforms: map[string]bool{"telegram": true}}, event)
	if err != nil {
		return err
	}
	in.DeliveryTarget = target
	in.MediaPaths = append([]string(nil), files...)
	_, err = a.accept.Accept(in)
	if errors.Is(err, model.ErrDuplicate) {
		return nil
	}
	return err
}

func (a *Adapter) attachments(m message) ([]attachment, error) {
	var out []attachment
	if len(m.Photo) > 0 {
		best := m.Photo[0]
		for _, p := range m.Photo[1:] {
			if int64(p.Width)*int64(p.Height) > int64(best.Width)*int64(best.Height) {
				best = p
			}
		}
		if best.FileID == "" || best.FileSize < 0 || best.FileSize > a.cfg.MaxDownloadBytes {
			return nil, ErrTooLarge
		}
		out = append(out, attachment{FileID: best.FileID, MIME: "image/jpeg", DeclaredSize: best.FileSize, Image: true})
	}
	if m.Document != nil {
		mt := cleanMIME(m.Document.MIME)
		if !a.cfg.AllowedDocuments[mt] || m.Document.FileID == "" || m.Document.FileSize < 0 || m.Document.FileSize > a.cfg.MaxDownloadBytes {
			return nil, ErrUnsupported
		}
		out = append(out, attachment{FileID: m.Document.FileID, MIME: mt, Name: m.Document.FileName, DeclaredSize: m.Document.FileSize, Image: strings.HasPrefix(mt, "image/")})
	}
	return out, nil
}

func (a *Adapter) fetch(ctx context.Context, att attachment) (string, error) {
	if a.media == nil {
		return "", ErrUnsupported
	}
	data, headerMIME, err := a.api.Download(ctx, att.FileID, a.cfg.MaxDownloadBytes)
	if err != nil {
		return "", err
	}
	if att.DeclaredSize > 0 && int64(len(data)) > att.DeclaredSize {
		return "", ErrTooLarge
	}
	detected := cleanMIME(http.DetectContentType(data))
	header := cleanMIME(headerMIME)
	if header != "" && header != "application/octet-stream" && header != detected {
		return "", ErrUnsupported
	}
	if att.Image {
		if detected != "image/jpeg" && detected != "image/png" && detected != "image/gif" {
			return "", ErrUnsupported
		}
		cfg, _, err := image.DecodeConfig(bytes.NewReader(data))
		if err != nil || cfg.Width <= 0 || cfg.Height <= 0 || int64(cfg.Width)*int64(cfg.Height) > a.cfg.MaxImagePixels {
			return "", ErrUnsupported
		}
	} else {
		if detected != att.MIME {
			// text/plain is frequently served as UTF-8 without an exact header.
			if !(att.MIME == "text/plain" && utf8.Valid(data) && !strings.ContainsRune(string(data), '\x00')) {
				return "", ErrUnsupported
			}
		}
	}
	path, err := a.media.Put(data, a.now())
	if err != nil {
		return "", err
	}
	return path, nil
}

func (a *Adapter) advance(ctx context.Context) error {
	var minPending int64 = -1
	var maxObserved int64 = -1
	for id := range a.observed {
		if id > maxObserved {
			maxObserved = id
		}
		if !a.done[id] && (minPending < 0 || id < minPending) {
			minPending = id
		}
	}
	next := a.next
	if minPending >= 0 {
		if minPending > next {
			next = minPending
		}
	} else if maxObserved >= next {
		next = maxObserved + 1
	}
	if next == a.next {
		return nil
	}
	if err := a.checkpoint.Commit(ctx, next); err != nil {
		return err
	}
	a.next = next
	for id := range a.observed {
		if id < next {
			delete(a.observed, id)
			delete(a.done, id)
		}
	}
	return nil
}

func cleanMIME(s string) string {
	if s == "" {
		return ""
	}
	mt, _, err := mime.ParseMediaType(s)
	if err != nil {
		return ""
	}
	return strings.ToLower(mt)
}
func intString(v int64) string {
	if v == 0 {
		return ""
	}
	return strconv.FormatInt(v, 10)
}
func firstNonempty(a, b string) string {
	if a != "" {
		return a
	}
	return b
}
