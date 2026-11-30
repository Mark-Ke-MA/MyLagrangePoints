package telegram

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"image"
	"image/color"
	"image/png"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
	"unicode/utf8"

	"codex-persona-router/internal/model"
)

const (
	fakeToken   = "not-a-real-token"
	fakeAccount = "test-account"
	fakeOwner   = "owner-placeholder"
	fakeChat    = "conversation-placeholder"
	fakePersona = "test-persona"
)

type memoryCheckpoint struct {
	next    int64
	commits []int64
}

func (m *memoryCheckpoint) Load(context.Context) (int64, error) { return m.next, nil }
func (m *memoryCheckpoint) Commit(_ context.Context, n int64) error {
	if n < m.next {
		return errors.New("regression")
	}
	m.next = n
	m.commits = append(m.commits, n)
	return nil
}

type acceptRecorder struct {
	mu      sync.Mutex
	inputs  []model.Inbound
	seen    map[string]bool
	onInput func(model.Inbound) error
}

func (r *acceptRecorder) Accept(in model.Inbound) (model.Job, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.onInput != nil {
		if err := r.onInput(in); err != nil {
			return model.Job{}, err
		}
	}
	if r.seen == nil {
		r.seen = map[string]bool{}
	}
	if r.seen[in.EventKey] {
		return model.Job{}, model.ErrDuplicate
	}
	r.seen[in.EventKey] = true
	r.inputs = append(r.inputs, in)
	return model.Job{ID: "job-placeholder"}, nil
}

type mediaRecorder struct {
	data [][]byte
}

func (m *mediaRecorder) Put(b []byte, _ time.Time) (string, error) {
	m.data = append(m.data, append([]byte(nil), b...))
	return "/private/media/reference.img", nil
}

type scriptedAPI struct {
	t       *testing.T
	mu      sync.Mutex
	polls   [][]wireUpdate
	files   map[string][]byte
	mimes   map[string]string
	methods []string
	sends   []string
	sendN   int
	handler func(string, http.ResponseWriter, *http.Request) bool
}

func (s *scriptedAPI) server() *httptest.Server {
	return httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		s.mu.Lock()
		defer s.mu.Unlock()
		parts := strings.Split(strings.Trim(r.URL.Path, "/"), "/")
		method := parts[len(parts)-1]
		s.methods = append(s.methods, method)
		if s.handler != nil && s.handler(method, w, r) {
			return
		}
		w.Header().Set("Content-Type", "application/json")
		switch method {
		case "getUpdates":
			var result []wireUpdate
			if len(s.polls) > 0 {
				result = s.polls[0]
				s.polls = s.polls[1:]
			}
			writeAPI(s.t, w, result)
		case "getFile":
			var req struct {
				FileID string `json:"file_id"`
			}
			if json.NewDecoder(r.Body).Decode(&req) != nil {
				s.t.Fatal("bad getFile request")
			}
			writeAPI(s.t, w, map[string]string{"file_path": "objects/" + req.FileID})
		case "sendMessage":
			var req struct {
				Text string `json:"text"`
			}
			if json.NewDecoder(r.Body).Decode(&req) != nil {
				s.t.Fatal("bad send request")
			}
			s.sends = append(s.sends, req.Text)
			s.sendN++
			writeAPI(s.t, w, map[string]int{"message_id": s.sendN})
		default:
			if len(parts) >= 4 && parts[0] == "file" {
				id := parts[len(parts)-1]
				data, ok := s.files[id]
				if !ok {
					http.NotFound(w, r)
					return
				}
				w.Header().Set("Content-Type", s.mimes[id])
				w.Header().Set("Content-Length", intString(int64(len(data))))
				w.WriteHeader(http.StatusOK)
				_, _ = w.Write(data)
				return
			}
			http.NotFound(w, r)
		}
	}))
}

func writeAPI(t *testing.T, w http.ResponseWriter, result any) {
	t.Helper()
	if json.NewEncoder(w).Encode(map[string]any{"ok": true, "result": result}) != nil {
		t.Fatal("encode response")
	}
}

func TestTypingUsesNativeActionAndPreservesTopicWithoutReply(t *testing.T) {
	var calls int
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		if !strings.HasSuffix(r.URL.Path, "/sendChatAction") {
			t.Fatal("unexpected Telegram method")
		}
		var request map[string]any
		if json.NewDecoder(r.Body).Decode(&request) != nil {
			t.Fatal("invalid activity request")
		}
		if request["action"] != "typing" || request["chat_id"] != "conversation" ||
			request["message_thread_id"] != "topic" || request["reply_parameters"] != nil ||
			request["reply_to_message_id"] != nil {
			t.Fatal("typing request changed direct-message semantics")
		}
		writeAPI(t, w, true)
	}))
	defer server.Close()
	driver := Activity{API: HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}}
	target, _ := json.Marshal(deliveryTarget{ChatID: "conversation", Thread: "topic", ReplyTo: 42})
	if err := driver.Typing(context.Background(), target); err != nil || calls != 1 {
		t.Fatalf("calls=%d err=%v", calls, err)
	}
}

func rawMessage(messageID, from, chat int64, extra string) json.RawMessage {
	return json.RawMessage(`{"message_id":` + intString(messageID) + `,"from":{"id":` + intString(from) + `},"chat":{"id":` + intString(chat) + `}` + extra + `}`)
}

func testAdapter(t *testing.T, api HTTPClient, cp Checkpoint, accept Acceptor, media MediaStore) *Adapter {
	t.Helper()
	auth := StaticBinding{Account: fakeAccount, Owner: fakeOwner, Conversation: fakeChat, Persona: fakePersona}
	a, err := NewAdapter(AdapterConfig{
		Persona: fakePersona, Account: fakeAccount, AlbumSettle: time.Second,
		AllowedDocuments: map[string]bool{"application/pdf": true, "text/plain": true, "image/png": true},
	}, api, auth, accept, cp, media)
	if err != nil {
		t.Fatal(err)
	}
	return a
}

func TestStaticBindingFailsClosed(t *testing.T) {
	b := StaticBinding{Account: "a", Owner: "o", Conversation: "c", Topic: "t", Persona: "p"}
	if got, err := b.Authorize(context.Background(), Route{Account: "a", User: "o", Conversation: "c", Topic: "t"}); err != nil || got.Persona != "p" {
		t.Fatal("valid binding rejected")
	}
	for _, route := range []Route{
		{Account: "wrong", User: "o", Conversation: "c", Topic: "t"},
		{Account: "a", User: "wrong", Conversation: "c", Topic: "t"},
		{Account: "a", User: "o", Conversation: "wrong", Topic: "t"},
		{Account: "a", User: "o", Conversation: "c"},
	} {
		if _, err := b.Authorize(context.Background(), route); !errors.Is(err, ErrUnauthorized) {
			t.Fatal("unauthorized route accepted")
		}
	}
}

func TestFileCheckpointPrivateAndMonotonic(t *testing.T) {
	root := filepath.Join(t.TempDir(), "private")
	cp, err := NewFileCheckpoint(filepath.Join(root, "telegram.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err := cp.Commit(context.Background(), 42); err != nil {
		t.Fatal(err)
	}
	if got, err := cp.Load(context.Background()); err != nil || got != 42 {
		t.Fatalf("checkpoint=%d err=%v", got, err)
	}
	for _, p := range []string{root, filepath.Join(root, "telegram.json")} {
		info, err := os.Stat(p)
		if err != nil || info.Mode().Perm()&0077 != 0 {
			t.Fatalf("unsafe permissions on %s", filepath.Base(p))
		}
	}
	if err := cp.Commit(context.Background(), 41); err == nil {
		t.Fatal("checkpoint regression accepted")
	}
}

func TestCheckpointReadAndCommitRejectSymlinkReplacement(t *testing.T) {
	root := filepath.Join(t.TempDir(), "private")
	path := filepath.Join(root, "checkpoint.json")
	cp, err := NewFileCheckpoint(path)
	if err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(root, "target.json")
	if err := os.WriteFile(target, []byte(`{"next_update_id":9}`), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, path); err != nil {
		t.Fatal(err)
	}
	if _, err := cp.Load(context.Background()); err == nil {
		t.Fatal("checkpoint followed symlink")
	}
	if err := cp.Commit(context.Background(), 10); err == nil {
		t.Fatal("checkpoint commit followed symlink")
	}
}

func TestUnauthorizedIsCheckpointedBeforeRichDecodeOrDownload(t *testing.T) {
	script := &scriptedAPI{t: t, polls: [][]wireUpdate{{{
		UpdateID: 10,
		Message:  rawMessage(1, 999, 123, `,"text":"private text","photo":[{"file_id":"must-not-download","file_size":1}]`),
	}}}}
	server := script.server()
	defer server.Close()
	cp := &memoryCheckpoint{}
	rec := &acceptRecorder{}
	a := testAdapter(t, HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}, cp, rec, &mediaRecorder{})
	if err := a.PollOnce(context.Background()); err != nil {
		t.Fatal(err)
	}
	if cp.next != 11 || len(rec.inputs) != 0 {
		t.Fatal("unauthorized update not safely consumed")
	}
	for _, method := range script.methods {
		if method == "getFile" {
			t.Fatal("download occurred before authorization")
		}
	}
}

func TestTextAcceptAndCheckpoint(t *testing.T) {
	script := &scriptedAPI{t: t, polls: [][]wireUpdate{{{
		UpdateID: 20,
		Message:  rawMessage(2, 7, 8, `,"text":" hello "`),
	}}}}
	server := script.server()
	defer server.Close()
	cp := &memoryCheckpoint{}
	rec := &acceptRecorder{}
	auth := StaticBinding{Account: fakeAccount, Owner: "7", Conversation: "8", Persona: fakePersona}
	a, _ := NewAdapter(AdapterConfig{Persona: fakePersona, Account: fakeAccount}, HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}, auth, rec, cp, nil)
	if err := a.PollOnce(context.Background()); err != nil {
		t.Fatal(err)
	}
	if cp.next != 21 || len(rec.inputs) != 1 || string(rec.inputs[0].Payload) != "hello" {
		t.Fatal("text was not durably accepted")
	}
	var target deliveryTarget
	if json.Unmarshal(rec.inputs[0].DeliveryTarget, &target) != nil || target.ChatID != "8" || target.ReplyTo != 2 {
		t.Fatal("opaque delivery target missing")
	}
}

func TestAlbumAggregatesAcrossPollingBatchesBeforeCheckpointPassesIt(t *testing.T) {
	first := wireUpdate{UpdateID: 30, Message: rawMessage(3, 7, 8, `,"media_group_id":"group","caption":"caption","photo":[{"file_id":"one","width":1,"height":1,"file_size":0}]`)}
	second := wireUpdate{UpdateID: 31, Message: rawMessage(4, 7, 8, `,"media_group_id":"group","photo":[{"file_id":"two","width":1,"height":1,"file_size":0}]`)}
	pngBytes := tinyPNG(t)
	script := &scriptedAPI{t: t, polls: [][]wireUpdate{{first}, {first, second}}, files: map[string][]byte{"one": pngBytes, "two": pngBytes}, mimes: map[string]string{"one": "image/png", "two": "image/png"}}
	server := script.server()
	defer server.Close()
	cp := &memoryCheckpoint{}
	rec := &acceptRecorder{}
	auth := StaticBinding{Account: fakeAccount, Owner: "7", Conversation: "8", Persona: fakePersona}
	a, _ := NewAdapter(AdapterConfig{Persona: fakePersona, Account: fakeAccount, AlbumSettle: time.Second}, HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}, auth, rec, cp, &mediaRecorder{})
	now := time.Unix(100, 0)
	a.now = func() time.Time { return now }
	if err := a.PollOnce(context.Background()); err != nil || cp.next != 30 || len(rec.inputs) != 0 {
		t.Fatalf("first batch crossed pending album: checkpoint=%d inputs=%d err=%v", cp.next, len(rec.inputs), err)
	}
	if err := a.PollOnce(context.Background()); err != nil || cp.next != 30 || len(rec.inputs) != 0 {
		t.Fatalf("second batch prematurely flushed: checkpoint=%d inputs=%d err=%v", cp.next, len(rec.inputs), err)
	}
	now = now.Add(2 * time.Second)
	if err := a.Flush(context.Background()); err != nil {
		t.Fatal(err)
	}
	if cp.next != 32 || len(rec.inputs) != 1 || len(rec.inputs[0].MediaPaths) != 2 ||
		strings.Contains(string(rec.inputs[0].Payload), "/private/media/reference.img") {
		t.Fatal("cross-batch album did not aggregate once")
	}
}

func TestPendingAlbumIsAcceptanceBarrierForLaterText(t *testing.T) {
	album := wireUpdate{UpdateID: 10, Message: rawMessage(3, 7, 8, `,"media_group_id":"a","caption":"album","photo":[{"file_id":"one","width":1,"height":1,"file_size":0}]`)}
	text := wireUpdate{UpdateID: 11, Message: rawMessage(4, 7, 8, `,"text":"later"`)}
	pngBytes := tinyPNG(t)
	script := &scriptedAPI{t: t, polls: [][]wireUpdate{{album, text}}, files: map[string][]byte{"one": pngBytes}, mimes: map[string]string{"one": "image/png"}}
	server := script.server()
	defer server.Close()
	cp, rec := &memoryCheckpoint{}, &acceptRecorder{}
	a, _ := NewAdapter(AdapterConfig{Persona: fakePersona, Account: fakeAccount, AlbumSettle: time.Hour}, HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}, StaticBinding{Account: fakeAccount, Owner: "7", Conversation: "8", Persona: fakePersona}, rec, cp, &mediaRecorder{})
	if err := a.PollOnce(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(rec.inputs) != 0 || cp.next != 10 {
		t.Fatal("later text crossed pending album")
	}
	if err := a.Flush(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(rec.inputs) != 2 || !strings.Contains(string(rec.inputs[0].Payload), "album") ||
		string(rec.inputs[1].Payload) != "later" || cp.next != 12 {
		t.Fatal("album/text order was not preserved")
	}
}

func TestInterleavedAlbumsAreAcceptedByFirstUpdateOrder(t *testing.T) {
	updates := []wireUpdate{
		{UpdateID: 10, Message: rawMessage(3, 7, 8, `,"media_group_id":"a","caption":"album-a","photo":[{"file_id":"a1","width":1,"height":1,"file_size":0}]`)},
		{UpdateID: 11, Message: rawMessage(4, 7, 8, `,"media_group_id":"b","caption":"album-b","photo":[{"file_id":"b1","width":1,"height":1,"file_size":0}]`)},
		{UpdateID: 12, Message: rawMessage(5, 7, 8, `,"media_group_id":"a","photo":[{"file_id":"a2","width":1,"height":1,"file_size":0}]`)},
		{UpdateID: 13, Message: rawMessage(6, 7, 8, `,"media_group_id":"b","photo":[{"file_id":"b2","width":1,"height":1,"file_size":0}]`)},
	}
	pngBytes := tinyPNG(t)
	files := map[string][]byte{"a1": pngBytes, "a2": pngBytes, "b1": pngBytes, "b2": pngBytes}
	mimes := map[string]string{"a1": "image/png", "a2": "image/png", "b1": "image/png", "b2": "image/png"}
	script := &scriptedAPI{t: t, polls: [][]wireUpdate{updates}, files: files, mimes: mimes}
	server := script.server()
	defer server.Close()
	cp, rec := &memoryCheckpoint{}, &acceptRecorder{}
	a, _ := NewAdapter(AdapterConfig{Persona: fakePersona, Account: fakeAccount, AlbumSettle: time.Hour}, HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}, StaticBinding{Account: fakeAccount, Owner: "7", Conversation: "8", Persona: fakePersona}, rec, cp, &mediaRecorder{})
	if err := a.PollOnce(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := a.Flush(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(rec.inputs) != 2 || !strings.Contains(string(rec.inputs[0].Payload), "album-a") ||
		!strings.Contains(string(rec.inputs[1].Payload), "album-b") || cp.next != 14 {
		t.Fatal("interleaved album order was not preserved")
	}
}

func TestAlbumFlushWaitsForEarliestAndIsMapOrderIndependent(t *testing.T) {
	baseNow := time.Unix(500, 0)
	for iteration := 0; iteration < 100; iteration++ {
		rec := &acceptRecorder{}
		a, err := NewAdapter(
			AdapterConfig{Persona: fakePersona, Account: fakeAccount, AlbumSettle: time.Minute},
			HTTPClient{},
			StaticBinding{Account: fakeAccount, Owner: fakeOwner, Conversation: fakeChat, Persona: fakePersona},
			rec,
			&memoryCheckpoint{},
			nil,
		)
		if err != nil {
			t.Fatal(err)
		}
		now := baseNow
		a.now = func() time.Time { return now }
		route := Route{Account: fakeAccount, User: fakeOwner, Conversation: fakeChat}
		binding := Binding{Owner: fakeOwner, Persona: fakePersona}
		// The later album is already settled; the earlier album is not. The
		// later album must not cross the first-update ordering barrier.
		a.albums["later"] = &album{
			first: 20, latest: 20, route: route, binding: binding,
			messages:  []message{{MessageID: 20, Caption: "later"}},
			updateIDs: []int64{20}, updated: now.Add(-2 * time.Minute),
		}
		a.albums["earlier"] = &album{
			first: 10, latest: 10, route: route, binding: binding,
			messages:  []message{{MessageID: 10, Caption: "earlier"}},
			updateIDs: []int64{10}, updated: now,
		}
		if err := a.flushAlbums(context.Background(), false); err != nil {
			t.Fatal(err)
		}
		if len(rec.inputs) != 0 || len(a.albums) != 2 {
			t.Fatal("settled later album crossed an unsettled earlier album")
		}
		now = now.Add(2 * time.Minute)
		if err := a.flushAlbums(context.Background(), false); err != nil {
			t.Fatal(err)
		}
		if len(rec.inputs) != 2 || string(rec.inputs[0].Payload) != "earlier" || string(rec.inputs[1].Payload) != "later" {
			t.Fatalf("album order depended on map iteration: iteration=%d", iteration)
		}
	}
}

func TestDownloadBoundariesBeforeDecode(t *testing.T) {
	pngBytes := tinyPNG(t)
	script := &scriptedAPI{t: t, files: map[string][]byte{"good": pngBytes, "wrong": []byte("not an image")}, mimes: map[string]string{"good": "image/png", "wrong": "image/png"}}
	server := script.server()
	defer server.Close()
	a := testAdapter(t, HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}, &memoryCheckpoint{}, &acceptRecorder{}, &mediaRecorder{})
	if _, err := a.fetch(context.Background(), attachment{FileID: "good", MIME: "image/png", Image: true}); err != nil {
		t.Fatal(err)
	}
	if _, err := a.fetch(context.Background(), attachment{FileID: "wrong", MIME: "image/png", Image: true}); !errors.Is(err, ErrUnsupported) {
		t.Fatal("invalid image bytes accepted")
	}
	a.cfg.MaxDownloadBytes = int64(len(pngBytes) - 1)
	if _, err := a.fetch(context.Background(), attachment{FileID: "good", MIME: "image/png", Image: true}); !errors.Is(err, ErrTooLarge) {
		t.Fatal("byte limit not enforced")
	}
}

func TestDeclaredOversizeAvoidsNetworkDownload(t *testing.T) {
	a := &Adapter{cfg: AdapterConfig{MaxDownloadBytes: 8}}
	_, err := a.attachments(message{Photo: []photoSize{{FileID: "x", Width: 1, Height: 1, FileSize: 9}}})
	if !errors.Is(err, ErrTooLarge) {
		t.Fatal("oversize declaration accepted")
	}
}

func TestChunkTextPreservesUnicodeAndPrefersNewline(t *testing.T) {
	text := strings.Repeat("界", 6) + "\n" + strings.Repeat("文", 6)
	chunks := ChunkText(text, 10)
	if strings.Join(chunks, "") != text || len(chunks) != 2 || !strings.HasSuffix(chunks[0], "\n") {
		t.Fatalf("bad chunks: %#v", chunks)
	}
	for _, c := range chunks {
		if !utf8.ValidString(c) || len([]rune(c)) > 10 {
			t.Fatal("invalid chunk")
		}
	}
}

func TestDeliveryClassification(t *testing.T) {
	t.Run("explicit rejection is retryable", func(t *testing.T) {
		script := &scriptedAPI{t: t, handler: func(method string, w http.ResponseWriter, _ *http.Request) bool {
			if method == "sendMessage" {
				http.Error(w, "busy", http.StatusTooManyRequests)
				return true
			}
			return false
		}}
		server := script.server()
		defer server.Close()
		err := (Delivery{API: HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}}).Send(context.Background(), deliveryJob("answer"))
		var uncertain *model.DeliveryUncertainError
		if err == nil || errors.As(err, &uncertain) {
			t.Fatal("definite rejection misclassified")
		}
	})
	t.Run("lost acknowledgment is uncertain", func(t *testing.T) {
		script := &scriptedAPI{t: t, handler: func(method string, w http.ResponseWriter, _ *http.Request) bool {
			if method == "sendMessage" {
				w.Header().Set("Content-Type", "application/json")
				_, _ = w.Write([]byte(`{"ok":true,"result":`))
				return true
			}
			return false
		}}
		server := script.server()
		defer server.Close()
		err := (Delivery{API: HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}}).Send(context.Background(), deliveryJob("answer"))
		var uncertain *model.DeliveryUncertainError
		if !errors.As(err, &uncertain) {
			t.Fatal("lost acknowledgment was retryable")
		}
	})
}

func TestMultipartDeliveryFailureClassification(t *testing.T) {
	cases := []struct {
		name        string
		failAt      int
		failureBody string
		status      int
		uncertain   bool
	}{
		{name: "first explicit rejection remains retryable", failAt: 1, status: http.StatusTooManyRequests},
		{name: "second explicit rejection is uncertain", failAt: 2, status: http.StatusTooManyRequests, uncertain: true},
		{name: "second invalid acknowledgement is uncertain", failAt: 2, status: http.StatusOK, failureBody: `{"ok":true,"result":`, uncertain: true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			calls := 0
			script := &scriptedAPI{t: t, handler: func(method string, w http.ResponseWriter, _ *http.Request) bool {
				if method != "sendMessage" {
					return false
				}
				calls++
				if calls == tc.failAt {
					if tc.status != http.StatusOK {
						http.Error(w, "rejected", tc.status)
					} else {
						_, _ = w.Write([]byte(tc.failureBody))
					}
					return true
				}
				writeAPI(t, w, map[string]int{"message_id": calls})
				return true
			}}
			server := script.server()
			defer server.Close()
			text := strings.Repeat("x", telegramMessageRunes+1)
			err := (Delivery{API: HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}}).Send(context.Background(), deliveryJob(text))
			var uncertain *model.DeliveryUncertainError
			if err == nil || errors.As(err, &uncertain) != tc.uncertain {
				t.Fatalf("wrong classification: %v", err)
			}
		})
	}
	t.Run("second transport failure is uncertain", func(t *testing.T) {
		calls := 0
		transport := roundTripFunc(func(_ *http.Request) (*http.Response, error) {
			calls++
			if calls == 2 {
				return nil, errors.New("synthetic transport loss")
			}
			return &http.Response{
				StatusCode: http.StatusOK,
				Header:     make(http.Header),
				Body:       io.NopCloser(strings.NewReader(`{"ok":true,"result":{"message_id":1}}`)),
			}, nil
		})
		api := HTTPClient{BaseURL: "https://synthetic.invalid", Token: fakeToken, Client: &http.Client{Transport: transport}}
		err := (Delivery{API: api}).Send(context.Background(), deliveryJob(strings.Repeat("x", telegramMessageRunes+1)))
		var uncertain *model.DeliveryUncertainError
		if !errors.As(err, &uncertain) {
			t.Fatalf("transport loss not uncertain: %v", err)
		}
	})
}

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestHTTPClientNeverFollowsRedirects(t *testing.T) {
	for _, injected := range []bool{false, true} {
		t.Run(fmt.Sprintf("api injected=%v", injected), func(t *testing.T) {
			var targetCalls int
			target := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { targetCalls++ }))
			defer target.Close()
			source := httptest.NewServer(http.RedirectHandler(target.URL+"/capture", http.StatusFound))
			defer source.Close()
			var client *http.Client
			if injected {
				client = source.Client()
			}
			api := HTTPClient{BaseURL: source.URL, Token: fakeToken, Client: client}
			_, _ = api.GetUpdates(context.Background(), 0, 0)
			if targetCalls != 0 {
				t.Fatal("API redirect target was accessed")
			}
		})
	}
	t.Run("file download redirect is not followed", func(t *testing.T) {
		var targetCalls int
		target := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { targetCalls++ }))
		defer target.Close()
		source := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if strings.HasSuffix(r.URL.Path, "/getFile") {
				writeAPI(t, w, map[string]string{"file_path": "image.png"})
				return
			}
			http.Redirect(w, r, target.URL+"/capture", http.StatusFound)
		}))
		defer source.Close()
		api := HTTPClient{BaseURL: source.URL, Token: fakeToken, Client: source.Client()}
		_, _, _ = api.Download(context.Background(), "file", 1024)
		if targetCalls != 0 {
			t.Fatal("file redirect target was accessed")
		}
	})
}

func TestDeliveryChunksWithoutQuotingAndPreservesTopic(t *testing.T) {
	var requests []map[string]any
	script := &scriptedAPI{t: t, handler: func(method string, w http.ResponseWriter, r *http.Request) bool {
		if method != "sendMessage" {
			return false
		}
		var req map[string]any
		if json.NewDecoder(r.Body).Decode(&req) != nil {
			t.Fatal("bad request")
		}
		requests = append(requests, req)
		writeAPI(t, w, map[string]int{"message_id": len(requests)})
		return true
	}}
	server := script.server()
	defer server.Close()
	text := strings.Repeat("x", telegramMessageRunes+5)
	if err := (Delivery{API: HTTPClient{BaseURL: server.URL, Token: fakeToken, Client: server.Client()}}).Send(context.Background(), deliveryJob(text)); err != nil {
		t.Fatal(err)
	}
	if len(requests) != 2 {
		t.Fatal("chunk delivery count wrong")
	}
	for _, request := range requests {
		if request["reply_parameters"] != nil {
			t.Fatal("direct delivery unexpectedly quoted source message")
		}
		if request["message_thread_id"] != "topic" {
			t.Fatal("topic binding was not preserved")
		}
	}
}

func TestTokenNeverAppearsInClientError(t *testing.T) {
	api := HTTPClient{BaseURL: "http://127.0.0.1:1", Token: fakeToken, Client: &http.Client{Timeout: 20 * time.Millisecond}}
	_, err := api.GetUpdates(context.Background(), 0, 0)
	if err == nil || strings.Contains(err.Error(), fakeToken) {
		t.Fatal("credential exposed in error")
	}
}

func deliveryJob(text string) model.Job {
	target, _ := json.Marshal(deliveryTarget{ChatID: fakeChat, Thread: "topic", ReplyTo: 1})
	return model.Job{DeliveryTarget: target, Result: []byte(text)}
}

func tinyPNG(t *testing.T) []byte {
	t.Helper()
	img := image.NewRGBA(image.Rect(0, 0, 2, 2))
	img.Set(0, 0, color.White)
	var b bytes.Buffer
	if png.Encode(&b, img) != nil {
		t.Fatal("encode png")
	}
	return b.Bytes()
}
