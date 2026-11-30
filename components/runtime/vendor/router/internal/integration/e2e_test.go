package integration

import (
	"bytes"
	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/media"
	"codex-persona-router/internal/platform/feishu"
	"codex-persona-router/internal/platform/telegram"
	"codex-persona-router/internal/router"
	"codex-persona-router/internal/service"
	"codex-persona-router/internal/store"
	"context"
	"encoding/json"
	"image"
	"image/color"
	"image/png"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

type memoryCheckpoint struct{ next int64 }

func (m *memoryCheckpoint) Load(context.Context) (int64, error) { return m.next, nil }
func (m *memoryCheckpoint) Commit(_ context.Context, next int64) error {
	m.next = next
	return nil
}

type fakeFeishuConnection struct{}

func (fakeFeishuConnection) Listen(ctx context.Context, _ func(context.Context, feishu.MessageEvent) error) error {
	<-ctx.Done()
	return ctx.Err()
}

type fakeFeishuAPI struct {
	image []byte
	ack   chan struct{}
}

func (f *fakeFeishuAPI) DownloadImage(context.Context, string, string, int64) ([]byte, error) {
	return append([]byte(nil), f.image...), nil
}
func (f *fakeFeishuAPI) SendText(context.Context, string, string, string) (feishu.ReplyOutcome, error) {
	select {
	case <-f.ack:
	default:
		close(f.ack)
	}
	return feishu.ReplyOutcome{Submitted: true, Acknowledged: true}, nil
}

func TestTelegramImageToCanonicalLocalImageAndAcknowledgedOutbox(t *testing.T) {
	imageBytes := tinyPNG(t)
	ack := make(chan struct{})
	var polls int
	var server *httptest.Server
	server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		switch {
		case strings.HasSuffix(r.URL.Path, "/getUpdates"):
			polls++
			if polls == 1 {
				_, _ = w.Write([]byte(`{"ok":true,"result":[{"update_id":1,"message":{"message_id":9,"from":{"id":7},"chat":{"id":8},"caption":"inspect","photo":[{"file_id":"photo","width":2,"height":2,"file_size":10000}]}}]}`))
			} else {
				_, _ = w.Write([]byte(`{"ok":true,"result":[]}`))
			}
		case strings.HasSuffix(r.URL.Path, "/getFile"):
			_, _ = w.Write([]byte(`{"ok":true,"result":{"file_path":"images/photo.png"}}`))
		case strings.Contains(r.URL.Path, "/file/"):
			w.Header().Set("Content-Type", "image/png")
			_, _ = w.Write(imageBytes)
		case strings.HasSuffix(r.URL.Path, "/sendMessage"):
			select {
			case <-ack:
			default:
				close(ack)
			}
			_, _ = w.Write([]byte(`{"ok":true,"result":{"message_id":10}}`))
		default:
			http.NotFound(w, r)
		}
	}))
	defer server.Close()

	env := newEnvironment(t, "telegram", "acct", "8")
	api := telegram.HTTPClient{BaseURL: server.URL, Token: "synthetic-token", Client: server.Client()}
	cp := &memoryCheckpoint{}
	adapter, err := telegram.NewAdapter(
		telegram.AdapterConfig{Persona: "persona", Account: "acct", AlbumSettle: time.Millisecond},
		api,
		telegram.StaticBinding{Account: "acct", Owner: "7", Conversation: "8", Persona: "persona"},
		env.router, cp, env.media,
	)
	if err != nil {
		t.Fatal(err)
	}
	env.setDelivery(service.FunctionalAdapter{
		Name: "telegram", RunFunc: func(ctx context.Context) error { <-ctx.Done(); return ctx.Err() },
		DeliverFunc: telegram.Delivery{API: api}.Send,
	})
	env.start(t)
	if err := adapter.PollOnce(context.Background()); err != nil {
		t.Fatal(err)
	}
	waitAck(t, ack)
	env.stop(t)
	env.assertLocalImage(t)
}

func TestFeishuImageToCanonicalLocalImageAndAcknowledgedOutbox(t *testing.T) {
	env := newEnvironment(t, "feishu", "bot", "chat")
	api := &fakeFeishuAPI{image: tinyPNG(t), ack: make(chan struct{})}
	adapter, err := feishu.New(feishu.Config{
		Pairing: feishu.Pairing{
			PersonaID: "persona", BotAccountID: "bot", OwnerOpenID: "owner",
			ConversationID: "chat",
		},
		MaxImageBytes: 1 << 20,
	}, fakeFeishuConnection{}, api, env.media, env.router)
	if err != nil {
		t.Fatal(err)
	}
	delivery, err := feishu.NewDelivery(api, "bot", 24_000)
	if err != nil {
		t.Fatal(err)
	}
	env.setDelivery(service.FunctionalAdapter{
		Name: "feishu", RunFunc: func(ctx context.Context) error { <-ctx.Done(); return ctx.Err() },
		DeliverFunc: delivery.Send,
	})
	env.start(t)
	err = adapter.Handle(context.Background(), feishu.MessageEvent{
		EventType: feishu.MessageReceiveV1, BotAccountID: "bot", EventID: "event",
		MessageID: "message", SenderOpenID: "owner", ConversationID: "chat",
		MessageType: "image", Content: []byte(`{"image_key":"image"}`),
	})
	if err != nil {
		t.Fatal(err)
	}
	waitAck(t, api.ack)
	env.stop(t)
	env.assertLocalImage(t)
}

type environment struct {
	root     string
	store    *store.Store
	media    *media.Store
	codex    *codexapp.Client
	router   *router.Router
	captured chan []map[string]string
	ctx      context.Context
	cancel   context.CancelFunc
	done     chan error
}

func newEnvironment(t *testing.T, platform, account, conversation string) *environment {
	t.Helper()
	root, err := os.MkdirTemp("/tmp", "router-e2e-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(root) })
	state := filepath.Join(root, "state")
	if err := os.Mkdir(state, 0700); err != nil {
		t.Fatal(err)
	}
	st, err := store.Open(filepath.Join(state, "router.db"), "persona", bytes.Repeat([]byte{1}, 32))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { st.Close() })
	owner := "owner"
	if platform == "telegram" {
		owner = "7"
	}
	if err := st.Bootstrap("thread-main", []store.OwnerBinding{{
		Platform: platform, Account: account, Owner: owner,
	}}, []store.EndpointBinding{{
		Platform: platform, Account: account, Conversation: conversation,
	}}); err != nil {
		t.Fatal(err)
	}
	mediaStore, err := media.NewWithLedger(filepath.Join(state, "media"), 8<<20, 1<<20, time.Hour, st)
	if err != nil {
		t.Fatal(err)
	}
	captured := make(chan []map[string]string, 1)
	startFakeCanonical(t, root, captured)
	ctx, cancel := context.WithCancel(context.Background())
	client, err := codexapp.New(ctx, codexapp.Config{
		CodexHome: root, Workspace: root, ResponseTimeout: 2 * time.Second,
		PermissionProfile: "persona-standard", MainApprovalPolicy: "on-request",
		PlatformApprovalPolicy: "never",
	})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(client.Close)
	return &environment{
		root: root, store: st, media: mediaStore, codex: client,
		router:   router.New(st, client, nil, "test-worker", 1),
		captured: captured, ctx: ctx, cancel: cancel, done: make(chan error, 1),
	}
}

func (e *environment) setDelivery(adapter service.Adapter) {
	mux, _ := service.NewDeliveryMux([]service.Adapter{adapter})
	e.router = router.New(e.store, e.codex, mux, "test-worker", 1)
	e.router.SetMedia(e.media)
}

func (e *environment) start(t *testing.T) {
	t.Helper()
	go func() { e.done <- e.router.Run(e.ctx) }()
}

func (e *environment) stop(t *testing.T) {
	t.Helper()
	e.router.Drain()
	e.cancel()
	select {
	case err := <-e.done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("router did not stop")
	}
}

func (e *environment) assertLocalImage(t *testing.T) {
	t.Helper()
	select {
	case input := <-e.captured:
		if len(input) != 2 || input[1]["type"] != "localImage" ||
			!filepath.IsAbs(input[1]["path"]) || strings.Contains(input[0]["text"], input[1]["path"]) {
			t.Fatalf("invalid canonical input: %#v", input)
		}
	case <-time.After(time.Second):
		t.Fatal("canonical input not captured")
	}
}

func waitAck(t *testing.T, ack <-chan struct{}) {
	t.Helper()
	select {
	case <-ack:
	case <-time.After(3 * time.Second):
		t.Fatal("platform acknowledgement not observed")
	}
}

func startFakeCanonical(t *testing.T, home string, captured chan<- []map[string]string) {
	t.Helper()
	socket := filepath.Join(home, "app-server-control", "app-server-control.sock")
	if err := os.MkdirAll(filepath.Dir(socket), 0700); err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("unix", socket)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { listener.Close() })
	server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		conn, err := (&websocket.Upgrader{}).Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()
		var request map[string]any
		if conn.ReadJSON(&request) != nil {
			return
		}
		_ = conn.WriteJSON(map[string]any{"id": 0, "result": map[string]any{}})
		if conn.ReadJSON(&request) != nil || conn.ReadJSON(&request) != nil {
			return
		}
		resumeID := int(request["id"].(float64))
		_ = conn.WriteJSON(map[string]any{"id": resumeID, "result": map[string]any{
			"thread": map[string]any{"status": map[string]any{"type": "idle"}},
		}})
		if conn.ReadJSON(&request) != nil {
			return
		}
		params := request["params"].(map[string]any)
		encoded, _ := json.Marshal(params["input"])
		var input []map[string]string
		_ = json.Unmarshal(encoded, &input)
		captured <- input
		turnID, threadID := "fake-turn", params["threadId"].(string)
		_ = conn.WriteJSON(map[string]any{"method": "item/completed", "params": map[string]any{
			"threadId": threadID, "turnId": turnID,
			"item": map[string]any{"type": "agentMessage", "text": "reply"},
		}})
		_ = conn.WriteJSON(map[string]any{"method": "turn/completed", "params": map[string]any{
			"threadId": threadID, "turn": map[string]any{"id": turnID},
		}})
		requestID := int(request["id"].(float64))
		_ = conn.WriteJSON(map[string]any{"id": requestID, "result": map[string]any{
			"turn": map[string]any{"id": turnID},
		}})
		if conn.ReadJSON(&request) != nil || request["method"] != "thread/settings/update" {
			return
		}
		restoreParams, _ := request["params"].(map[string]any)
		if restoreParams["approvalPolicy"] != "on-request" {
			return
		}
		restoreID := int(request["id"].(float64))
		_ = conn.WriteJSON(map[string]any{"id": restoreID, "result": map[string]any{}})
	})}
	go server.Serve(listener)
	t.Cleanup(func() { server.Close() })
}

func tinyPNG(t *testing.T) []byte {
	t.Helper()
	img := image.NewRGBA(image.Rect(0, 0, 2, 2))
	img.Set(0, 0, color.RGBA{R: 255, A: 255})
	var buffer bytes.Buffer
	if err := png.Encode(&buffer, img); err != nil {
		t.Fatal(err)
	}
	return buffer.Bytes()
}
