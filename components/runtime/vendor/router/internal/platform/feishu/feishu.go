// Package feishu adapts the official Feishu long-connection and message APIs to
// the router's platform-neutral acceptance and delivery contracts.
//
// Official SDK coupling is isolated in sdk_official.go. The durable adapter in
// this file depends only on narrow transport interfaces so ordering, pairing and
// uncertainty behavior remain independently testable.
package feishu

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"path/filepath"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"codex-persona-router/internal/adapters"
	"codex-persona-router/internal/model"
)

const (
	Platform         = "feishu"
	MessageReceiveV1 = "im.message.receive_v1"
	defaultMaxReply  = 24_000
)

var (
	ErrNotPaired        = errors.New("feishu endpoint is not paired")
	ErrUnsupportedType  = errors.New("unsupported feishu message type")
	ErrMalformedEvent   = errors.New("malformed feishu event")
	ErrMalformedContent = errors.New("malformed feishu message content")
)

// Pairing is the immutable, owner-approved binding for one persona adapter.
// TopicID is optional; an empty topic pairs the top-level conversation only.
type Pairing struct {
	PersonaID      string
	BotAccountID   string
	OwnerOpenID    string
	ConversationID string
	TopicID        string
}

func (p Pairing) validate() error {
	if p.PersonaID == "" || p.BotAccountID == "" || p.OwnerOpenID == "" || p.ConversationID == "" {
		return fmt.Errorf("incomplete feishu pairing")
	}
	return nil
}

// MessageEvent is the minimal representation produced by an official SDK
// wrapper for im.message.receive_v1. Content remains opaque until pairing has
// succeeded. For documented Feishu message types:
//   - text:  {"text":"..."}
//   - image: {"image_key":"..."}
//   - post:  {"title":"...","content":[[{"tag":"text","text":"..."}]]}
type MessageEvent struct {
	EventType      string
	BotAccountID   string
	EventID        string
	MessageID      string
	SenderOpenID   string
	ConversationID string
	TopicID        string
	MessageType    string
	Content        []byte
}

// LongConnection is implemented by the thin official-SDK wrapper. Listen must
// register handler for im.message.receive_v1 before starting the SDK client's
// persistent connection, and return when ctx is cancelled or the SDK stops.
type LongConnection interface {
	Listen(context.Context, func(context.Context, MessageEvent) error) error
}

// MessageAPI is the authenticated official-SDK message/media boundary.
// DownloadImage must fetch the image resource for messageID/imageKey and enforce
// the caller-provided response limit while streaming.
type MessageAPI interface {
	DownloadImage(ctx context.Context, messageID, imageKey string, maxBytes int64) ([]byte, error)
	SendText(ctx context.Context, conversationID, text, idempotencyKey string) (ReplyOutcome, error)
}

// ReplyOutcome records whether the SDK crossed the delivery ambiguity boundary.
// Submitted means the API request may have reached Feishu; Acknowledged means a
// successful Feishu response was received.
type ReplyOutcome struct {
	Submitted    bool
	Acknowledged bool
}

// Acceptor is the only router operation visible to this adapter.
type Acceptor interface {
	Accept(model.Inbound) (model.Job, error)
}

// Quarantine is normally backed by internal/media.Store.
type Quarantine interface {
	Put([]byte, time.Time) (string, error)
}

type Config struct {
	Pairing       Pairing
	MaxImageBytes int64
	MaxReplyBytes int
	Now           func() time.Time
}

type Adapter struct {
	cfg        Config
	connection LongConnection
	api        MessageAPI
	quarantine Quarantine
	acceptor   Acceptor
	handleMu   sync.Mutex
}

func New(cfg Config, connection LongConnection, api MessageAPI, quarantine Quarantine, acceptor Acceptor) (*Adapter, error) {
	if err := cfg.Pairing.validate(); err != nil {
		return nil, err
	}
	if connection == nil || api == nil || quarantine == nil || acceptor == nil {
		return nil, fmt.Errorf("incomplete feishu adapter dependencies")
	}
	if cfg.MaxImageBytes <= 0 {
		return nil, fmt.Errorf("invalid feishu image limit")
	}
	if cfg.MaxReplyBytes <= 0 {
		cfg.MaxReplyBytes = defaultMaxReply
	}
	if cfg.Now == nil {
		cfg.Now = time.Now
	}
	return &Adapter{cfg: cfg, connection: connection, api: api, quarantine: quarantine, acceptor: acceptor}, nil
}

// Run owns no goroutines; lifecycle and reconnect policy remain with the
// injected official SDK wrapper.
func (a *Adapter) Run(ctx context.Context) error {
	return a.connection.Listen(ctx, a.Handle)
}

// Handle authenticates and binds before parsing content or performing media IO.
// It never invokes Codex and never creates or resolves a concrete thread.
func (a *Adapter) Handle(ctx context.Context, e MessageEvent) error {
	a.handleMu.Lock()
	defer a.handleMu.Unlock()
	if err := a.authenticate(e); err != nil {
		return err
	}
	text, imageKey, err := normalizeContent(e.MessageType, e.Content)
	if err != nil {
		// Unsupported or structurally invalid content is deterministic: retrying
		// the same Feishu event cannot make it parseable. Acknowledge and ignore
		// it so the long-connection callback does not create a 500 retry storm.
		// Authentication failures and operational errors still propagate.
		if errors.Is(err, ErrUnsupportedType) || errors.Is(err, ErrMalformedContent) {
			return nil
		}
		return err
	}
	var mediaPaths []string
	if imageKey != "" {
		data, err := a.api.DownloadImage(ctx, e.MessageID, imageKey, a.cfg.MaxImageBytes)
		if err != nil {
			return fmt.Errorf("feishu image download failed: %w", err)
		}
		path, err := a.quarantine.Put(data, a.cfg.Now())
		if err != nil {
			return fmt.Errorf("feishu image quarantine failed: %w", err)
		}
		if !filepath.IsAbs(path) {
			return fmt.Errorf("feishu quarantine returned non-absolute path")
		}
		text = "用户通过飞书发送了一张图片。"
		mediaPaths = []string{path}
	}
	target, err := json.Marshal(deliveryTarget{
		Account:      e.BotAccountID,
		Conversation: e.ConversationID,
		Topic:        e.TopicID,
		ReplyTo:      e.MessageID,
	})
	if err != nil {
		return fmt.Errorf("encode feishu delivery target: %w", err)
	}
	_, err = a.acceptor.Accept(model.Inbound{
		Platform:       Platform,
		EventKey:       e.EventID,
		Account:        e.BotAccountID,
		Owner:          e.SenderOpenID,
		Conversation:   e.ConversationID,
		Topic:          e.TopicID,
		Payload:        []byte(text),
		DeliveryTarget: target,
		MediaPaths:     mediaPaths,
	})
	return err
}

func (a *Adapter) authenticate(e MessageEvent) error {
	p := a.cfg.Pairing
	if e.EventType != MessageReceiveV1 || e.EventID == "" || e.MessageID == "" {
		return ErrMalformedEvent
	}
	if e.BotAccountID != p.BotAccountID ||
		e.SenderOpenID != p.OwnerOpenID ||
		e.ConversationID != p.ConversationID ||
		e.TopicID != p.TopicID {
		return ErrNotPaired
	}
	return nil
}

func normalizeContent(kind string, content []byte) (text, imageKey string, err error) {
	switch kind {
	case "text":
		var body struct {
			Text string `json:"text"`
		}
		if json.Unmarshal(content, &body) != nil {
			return "", "", ErrMalformedContent
		}
		text = strings.TrimSpace(body.Text)
		if text == "" {
			return "", "", ErrMalformedContent
		}
		if len(text) > adapters.MaxTextBytes {
			text = adapters.OversizeTextNotice
		}
		return text, "", nil
	case "post":
		text, err := normalizePost(content)
		if err != nil {
			return "", "", err
		}
		return text, "", nil
	case "image":
		var body struct {
			ImageKey string `json:"image_key"`
		}
		if json.Unmarshal(content, &body) != nil || strings.TrimSpace(body.ImageKey) == "" {
			return "", "", ErrMalformedContent
		}
		return "", strings.TrimSpace(body.ImageKey), nil
	default:
		return "", "", ErrUnsupportedType
	}
}

type postBody struct {
	Title   string          `json:"title"`
	Content [][]postElement `json:"content"`
}

type postElement struct {
	Tag      string `json:"tag"`
	Text     string `json:"text"`
	UserName string `json:"user_name"`
}

// normalizePost extracts only user-visible text from Feishu rich-text posts.
// Styling is discarded, link targets and opaque resource/user identifiers are
// never forwarded, and non-text media is represented by a fixed local marker.
func normalizePost(content []byte) (string, error) {
	var raw map[string]json.RawMessage
	if json.Unmarshal(content, &raw) != nil {
		return "", ErrMalformedContent
	}

	bodyRaw := content
	if _, direct := raw["content"]; !direct {
		// Feishu receive events currently use the direct title/content shape.
		// Accept the documented send/localized shape as a compatibility input,
		// selecting one locale deterministically rather than duplicating text.
		bodyRaw = nil
		for _, locale := range []string{"zh_cn", "en_us", "ja_jp"} {
			if candidate, ok := raw[locale]; ok {
				bodyRaw = candidate
				break
			}
		}
		if bodyRaw == nil {
			return "", ErrMalformedContent
		}
	}

	var body postBody
	if json.Unmarshal(bodyRaw, &body) != nil {
		return "", ErrMalformedContent
	}

	lines := make([]string, 0, len(body.Content)+1)
	if title := strings.TrimSpace(body.Title); title != "" {
		lines = append(lines, title)
	}
	for _, paragraph := range body.Content {
		var line strings.Builder
		for _, element := range paragraph {
			switch element.Tag {
			case "text", "a", "code_block", "md":
				line.WriteString(element.Text)
			case "at":
				if name := strings.TrimSpace(element.UserName); name != "" {
					line.WriteString("@")
					line.WriteString(name)
				} else {
					line.WriteString("@mention")
				}
			case "img":
				line.WriteString("[Feishu rich-text image omitted]")
			case "media":
				line.WriteString("[Feishu rich-text media omitted]")
			case "emotion":
				line.WriteString("[emoji]")
			case "hr":
				line.WriteString("---")
			}
		}
		if text := strings.TrimSpace(line.String()); text != "" {
			lines = append(lines, text)
		}
	}
	text := strings.TrimSpace(strings.Join(lines, "\n"))
	if text == "" {
		return "", ErrMalformedContent
	}
	if len(text) > adapters.MaxTextBytes {
		return adapters.OversizeTextNotice, nil
	}
	return text, nil
}

func truncateUTF8(s string, limit int) string {
	if len(s) <= limit {
		return s
	}
	b := []byte(s[:limit])
	for len(b) > 0 && !utf8.Valid(b) {
		b = b[:len(b)-1]
	}
	return string(b)
}

type deliveryTarget struct {
	Account      string `json:"account"`
	Conversation string `json:"conversation"`
	Topic        string `json:"topic,omitempty"`
	ReplyTo      string `json:"reply_to"`
}

// Delivery implements router.Delivery for Feishu outbox jobs.
type Delivery struct {
	api           MessageAPI
	account       string
	maxReplyBytes int
}

func NewDelivery(api MessageAPI, botAccountID string, maxReplyBytes int) (*Delivery, error) {
	if api == nil || botAccountID == "" {
		return nil, fmt.Errorf("incomplete feishu delivery dependencies")
	}
	if maxReplyBytes <= 0 {
		maxReplyBytes = defaultMaxReply
	}
	return &Delivery{api: api, account: botAccountID, maxReplyBytes: maxReplyBytes}, nil
}

func (d *Delivery) Send(ctx context.Context, job model.Job) error {
	if job.Platform != Platform || job.ID == "" {
		return terminalDeliveryError(errors.New("invalid feishu outbox job"))
	}
	var target deliveryTarget
	if json.Unmarshal(job.DeliveryTarget, &target) != nil ||
		target.Account != d.account ||
		target.Conversation == "" ||
		target.ReplyTo == "" {
		return terminalDeliveryError(errors.New("invalid feishu delivery target"))
	}
	text := truncateUTF8(strings.TrimSpace(string(job.Result)), d.maxReplyBytes)
	if text == "" {
		return terminalDeliveryError(errors.New("empty feishu reply"))
	}
	outcome, err := d.api.SendText(ctx, target.Conversation, text, job.ID)
	if err != nil {
		if outcome.Submitted {
			return &model.DeliveryUncertainError{Err: fmt.Errorf("feishu delivery acknowledgement unavailable: %w", err)}
		}
		return fmt.Errorf("feishu delivery failed before submit: %w", err)
	}
	if !outcome.Submitted || !outcome.Acknowledged {
		return &model.DeliveryUncertainError{Err: errors.New("feishu delivery acknowledgement unavailable")}
	}
	return nil
}

// The core presently has retryable and uncertain terminal paths. Structurally
// invalid/permanent delivery failures use the terminal path so malformed jobs
// cannot be retried forever. The nested error preserves the true classification.
func terminalDeliveryError(err error) error {
	return &model.DeliveryUncertainError{Err: &PermanentDeliveryError{Err: err}}
}

type PermanentDeliveryError struct{ Err error }

func (e *PermanentDeliveryError) Error() string { return "permanent feishu delivery failure" }
func (e *PermanentDeliveryError) Unwrap() error { return e.Err }
