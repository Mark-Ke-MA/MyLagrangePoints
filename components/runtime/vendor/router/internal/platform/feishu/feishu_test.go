package feishu

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"codex-persona-router/internal/adapters"
	"codex-persona-router/internal/model"
)

type fakeReactionAPI struct {
	createdMessage, createdEmoji, deletedMessage, deletedReaction, foundMessage, foundEmoji string
	createID                                                                                string
}

func (f *fakeReactionAPI) CreateMessageReaction(_ context.Context, messageID, emoji string) (string, error) {
	f.createdMessage, f.createdEmoji = messageID, emoji
	return f.createID, nil
}
func (f *fakeReactionAPI) DeleteMessageReaction(_ context.Context, messageID, reactionID string) error {
	f.deletedMessage, f.deletedReaction = messageID, reactionID
	return nil
}
func (f *fakeReactionAPI) FindOwnMessageReaction(_ context.Context, messageID, emoji string) (string, bool, error) {
	f.foundMessage, f.foundEmoji = messageID, emoji
	return "reaction", true, nil
}

func TestActivityUsesInboundMessageAndConfiguredEmoji(t *testing.T) {
	api := &fakeReactionAPI{createID: "reaction"}
	driver := Activity{API: api, EmojiType: "SYNTHETIC"}
	target, _ := json.Marshal(deliveryTarget{Account: "account", Conversation: "conversation", ReplyTo: "message"})
	reaction, err := driver.CreateReaction(context.Background(), target)
	if err != nil || string(reaction) != "reaction" || api.createdMessage != "message" || api.createdEmoji != "SYNTHETIC" {
		t.Fatal("reaction create shape changed")
	}
	found, ok, err := driver.FindOwnReaction(context.Background(), target)
	if err != nil || !ok || string(found) != "reaction" || api.foundMessage != "message" || api.foundEmoji != "SYNTHETIC" {
		t.Fatal("reaction lookup shape changed")
	}
	if err := driver.DeleteReaction(context.Background(), target, reaction); err != nil ||
		api.deletedMessage != "message" || api.deletedReaction != "reaction" {
		t.Fatal("reaction delete shape changed")
	}
}

func TestActivityRejectsEmptyReactionAcknowledgement(t *testing.T) {
	api := &fakeReactionAPI{}
	driver := Activity{API: api, EmojiType: "SYNTHETIC"}
	target, _ := json.Marshal(deliveryTarget{ReplyTo: "message"})
	if _, err := driver.CreateReaction(context.Background(), target); err == nil {
		t.Fatal("empty reaction acknowledgement accepted")
	}
}

type fakeConnection struct {
	event MessageEvent
	calls int
}

func (f *fakeConnection) Listen(ctx context.Context, h func(context.Context, MessageEvent) error) error {
	f.calls++
	return h(ctx, f.event)
}

type fakeAPI struct {
	downloads    int
	replies      int
	image        []byte
	limit        int64
	messageID    string
	imageKey     string
	conversation string
	text         string
	key          string
	outcome      ReplyOutcome
	replyErr     error
}

func (f *fakeAPI) DownloadImage(_ context.Context, messageID, imageKey string, limit int64) ([]byte, error) {
	f.downloads++
	f.messageID, f.imageKey, f.limit = messageID, imageKey, limit
	return f.image, nil
}

func (f *fakeAPI) SendText(_ context.Context, conversation, text, key string) (ReplyOutcome, error) {
	f.replies++
	f.conversation, f.text, f.key = conversation, text, key
	return f.outcome, f.replyErr
}

type fakeQuarantine struct {
	puts int
	data []byte
	path string
}

func (f *fakeQuarantine) Put(data []byte, _ time.Time) (string, error) {
	f.puts++
	f.data = append([]byte(nil), data...)
	return f.path, nil
}

type fakeAcceptor struct {
	calls int
	in    model.Inbound
	err   error
}

func (f *fakeAcceptor) Accept(in model.Inbound) (model.Job, error) {
	f.calls++
	f.in = in
	return model.Job{ID: "job"}, f.err
}

func testPairing() Pairing {
	return Pairing{
		PersonaID:      "persona",
		BotAccountID:   "bot-account",
		OwnerOpenID:    "owner",
		ConversationID: "chat",
		TopicID:        "topic",
	}
}

func textEvent() MessageEvent {
	return MessageEvent{
		EventType:      MessageReceiveV1,
		BotAccountID:   "bot-account",
		EventID:        "event",
		MessageID:      "message",
		SenderOpenID:   "owner",
		ConversationID: "chat",
		TopicID:        "topic",
		MessageType:    "text",
		Content:        []byte(`{"text":"  hello  "}`),
	}
}

func newTestAdapter(t *testing.T, conn LongConnection, api *fakeAPI, q *fakeQuarantine, accept *fakeAcceptor) *Adapter {
	t.Helper()
	a, err := New(Config{
		Pairing:       testPairing(),
		MaxImageBytes: 1024,
		Now:           func() time.Time { return time.Unix(1, 0) },
	}, conn, api, q, accept)
	if err != nil {
		t.Fatal(err)
	}
	return a
}

func TestRunUsesInjectedLongConnectionAndUnifiedAccept(t *testing.T) {
	conn := &fakeConnection{event: textEvent()}
	api := &fakeAPI{}
	q := &fakeQuarantine{}
	accept := &fakeAcceptor{}
	a := newTestAdapter(t, conn, api, q, accept)
	if err := a.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	if conn.calls != 1 || accept.calls != 1 {
		t.Fatal("long connection did not reach unified accept")
	}
	if got := accept.in; got.Platform != Platform || got.EventKey != "event" ||
		got.Account != "bot-account" || got.Conversation != "chat" ||
		got.Topic != "topic" || string(got.Payload) != "hello" {
		t.Fatalf("unexpected normalized inbound: %#v", got)
	}
	if strings.Contains(string(accept.in.DeliveryTarget), "owner") {
		t.Fatal("owner identity leaked into delivery target")
	}
}

func TestOversizeTextIsReplacedRatherThanSilentlyTruncated(t *testing.T) {
	event := textEvent()
	body, err := json.Marshal(map[string]string{"text": strings.Repeat("x", adapters.MaxTextBytes+1)})
	if err != nil {
		t.Fatal(err)
	}
	event.Content = body
	accept := &fakeAcceptor{}
	a := newTestAdapter(t, &fakeConnection{event: event}, &fakeAPI{}, &fakeQuarantine{}, accept)
	if err := a.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	if string(accept.in.Payload) != adapters.OversizeTextNotice {
		t.Fatal("oversize Feishu input was retained or silently truncated")
	}
}

func TestPostVisibleTextIsNormalizedWithoutTargetsOrOpaqueIDs(t *testing.T) {
	e := textEvent()
	e.MessageType = "post"
	e.Content = []byte(`{
		"title":"  copied command  ",
		"content":[
			[
				{"tag":"text","text":"run "},
				{"tag":"a","text":"display link","href":"https://example.invalid/secret"},
				{"tag":"text","text":" then "},
				{"tag":"code_block","language":"BASH","text":"/usr/bin/true"}
			],
			[{"tag":"at","user_id":"opaque-user-id","user_name":"用户"}],
			[{"tag":"img","image_key":"opaque-image-key"}],
			[{"tag":"hr"}],
			[{"tag":"emotion","emoji_type":"SMILE"}]
		]
	}`)
	accept := &fakeAcceptor{}
	a := newTestAdapter(t, &fakeConnection{}, &fakeAPI{}, &fakeQuarantine{}, accept)
	if err := a.Handle(context.Background(), e); err != nil {
		t.Fatal(err)
	}
	got := string(accept.in.Payload)
	want := "copied command\nrun display link then /usr/bin/true\n@用户\n[Feishu rich-text image omitted]\n---\n[emoji]"
	if got != want {
		t.Fatalf("unexpected normalized post: %q", got)
	}
	for _, forbidden := range []string{"example.invalid", "opaque-user-id", "opaque-image-key"} {
		if strings.Contains(got, forbidden) {
			t.Fatalf("post leaked opaque target %q", forbidden)
		}
	}
}

func TestPostLocalizedCompatibilityShapeSelectsOneLocale(t *testing.T) {
	e := textEvent()
	e.MessageType = "post"
	e.Content = []byte(`{
		"zh_cn":{"title":"","content":[[{"tag":"text","text":"中文"}]]},
		"en_us":{"title":"","content":[[{"tag":"text","text":"English"}]]}
	}`)
	accept := &fakeAcceptor{}
	a := newTestAdapter(t, &fakeConnection{}, &fakeAPI{}, &fakeQuarantine{}, accept)
	if err := a.Handle(context.Background(), e); err != nil {
		t.Fatal(err)
	}
	if got := string(accept.in.Payload); got != "中文" {
		t.Fatalf("localized post was duplicated or selected unpredictably: %q", got)
	}
}

func TestOversizePostIsReplacedRatherThanSilentlyTruncated(t *testing.T) {
	e := textEvent()
	e.MessageType = "post"
	body, err := json.Marshal(map[string]any{
		"title": "",
		"content": [][]map[string]string{{{
			"tag":  "text",
			"text": strings.Repeat("界", adapters.MaxTextBytes),
		}}},
	})
	if err != nil {
		t.Fatal(err)
	}
	e.Content = body
	accept := &fakeAcceptor{}
	a := newTestAdapter(t, &fakeConnection{}, &fakeAPI{}, &fakeQuarantine{}, accept)
	if err := a.Handle(context.Background(), e); err != nil {
		t.Fatal(err)
	}
	if string(accept.in.Payload) != adapters.OversizeTextNotice {
		t.Fatal("oversize Feishu post was retained or silently truncated")
	}
}

func TestOwnerAndEndpointAuthenticateBeforeParseOrDownload(t *testing.T) {
	cases := []struct {
		name   string
		mutate func(*MessageEvent)
	}{
		{"owner", func(e *MessageEvent) { e.SenderOpenID = "attacker" }},
		{"account", func(e *MessageEvent) { e.BotAccountID = "other-bot" }},
		{"conversation", func(e *MessageEvent) { e.ConversationID = "other-chat" }},
		{"topic", func(e *MessageEvent) { e.TopicID = "other-topic" }},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			e := textEvent()
			tc.mutate(&e)
			e.MessageType = "image"
			e.Content = []byte(`{"image_key":"secret-key"}`)
			api := &fakeAPI{}
			q := &fakeQuarantine{}
			accept := &fakeAcceptor{}
			a := newTestAdapter(t, &fakeConnection{}, api, q, accept)
			if err := a.Handle(context.Background(), e); !errors.Is(err, ErrNotPaired) {
				t.Fatalf("got %v", err)
			}
			if api.downloads != 0 || q.puts != 0 || accept.calls != 0 {
				t.Fatal("unpaired event caused content/media side effect")
			}
		})
	}
}

func TestDocumentedImageIsDownloadedThenQuarantined(t *testing.T) {
	e := textEvent()
	e.MessageType = "image"
	e.Content = []byte(`{"image_key":"image-key"}`)
	api := &fakeAPI{image: []byte{0x89, 'P', 'N', 'G', 1, 2, 3, 4}}
	q := &fakeQuarantine{path: filepath.Join(t.TempDir(), "quarantine.img")}
	accept := &fakeAcceptor{}
	a := newTestAdapter(t, &fakeConnection{}, api, q, accept)
	if err := a.Handle(context.Background(), e); err != nil {
		t.Fatal(err)
	}
	if api.downloads != 1 || api.messageID != "message" || api.imageKey != "image-key" || api.limit != 1024 {
		t.Fatal("wrong official media request")
	}
	if q.puts != 1 || string(q.data) != string(api.image) {
		t.Fatal("image not quarantined")
	}
	if accept.calls != 1 || len(accept.in.MediaPaths) != 1 || accept.in.MediaPaths[0] != q.path ||
		strings.Contains(string(accept.in.Payload), q.path) {
		t.Fatal("quarantined image not passed through unified accept")
	}
}

type blockingImageAPI struct {
	entered chan struct{}
	release chan struct{}
}

func (b *blockingImageAPI) DownloadImage(context.Context, string, string, int64) ([]byte, error) {
	close(b.entered)
	<-b.release
	return []byte("image"), nil
}
func (b *blockingImageAPI) SendText(context.Context, string, string, string) (ReplyOutcome, error) {
	return ReplyOutcome{}, nil
}

type orderedAcceptor struct {
	mu     sync.Mutex
	events []model.Inbound
}

func (o *orderedAcceptor) Accept(in model.Inbound) (model.Job, error) {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.events = append(o.events, in)
	return model.Job{ID: "job"}, nil
}

func TestConcurrentCallbacksCannotOvertakeSlowImage(t *testing.T) {
	api := &blockingImageAPI{entered: make(chan struct{}), release: make(chan struct{})}
	accept := &orderedAcceptor{}
	q := &fakeQuarantine{path: filepath.Join(t.TempDir(), "image.img")}
	a, err := New(Config{Pairing: testPairing(), MaxImageBytes: 1024}, &fakeConnection{}, api, q, accept)
	if err != nil {
		t.Fatal(err)
	}
	image := textEvent()
	image.EventID, image.MessageID, image.MessageType, image.Content = "image-event", "image-message", "image", []byte(`{"image_key":"key"}`)
	text := textEvent()
	text.EventID, text.MessageID, text.Content = "text-event", "text-message", []byte(`{"text":"later"}`)
	results := make(chan error, 2)
	go func() { results <- a.Handle(context.Background(), image) }()
	<-api.entered
	go func() { results <- a.Handle(context.Background(), text) }()
	time.Sleep(20 * time.Millisecond)
	accept.mu.Lock()
	early := len(accept.events)
	accept.mu.Unlock()
	if early != 0 {
		t.Fatal("later event overtook image download")
	}
	close(api.release)
	for i := 0; i < 2; i++ {
		if err := <-results; err != nil {
			t.Fatal(err)
		}
	}
	accept.mu.Lock()
	defer accept.mu.Unlock()
	if len(accept.events) != 2 || accept.events[0].EventKey != "image-event" || accept.events[1].EventKey != "text-event" {
		t.Fatal("callback order was not serialized")
	}
}

func TestQuarantineMustReturnAbsolutePath(t *testing.T) {
	e := textEvent()
	e.MessageType = "image"
	e.Content = []byte(`{"image_key":"image-key"}`)
	api := &fakeAPI{image: []byte{0x89, 'P', 'N', 'G', 1, 2, 3, 4}}
	q := &fakeQuarantine{path: "relative.img"}
	accept := &fakeAcceptor{}
	a := newTestAdapter(t, &fakeConnection{}, api, q, accept)
	if err := a.Handle(context.Background(), e); err == nil {
		t.Fatal("relative quarantine path accepted")
	}
	if accept.calls != 0 {
		t.Fatal("unsafe path accepted")
	}
}

func TestUnsupportedAndMalformedContentAreAcknowledgedWithoutSideEffects(t *testing.T) {
	for _, e := range []MessageEvent{
		func() MessageEvent { x := textEvent(); x.MessageType = "file"; return x }(),
		func() MessageEvent { x := textEvent(); x.Content = []byte(`{"text":`); return x }(),
		func() MessageEvent { x := textEvent(); x.Content = []byte(`{"text":"  "}`); return x }(),
		func() MessageEvent {
			x := textEvent()
			x.MessageType, x.Content = "post", []byte(`{"title":"","content":[[{"tag":"unknown"}]]}`)
			return x
		}(),
	} {
		api := &fakeAPI{}
		q := &fakeQuarantine{}
		accept := &fakeAcceptor{}
		a := newTestAdapter(t, &fakeConnection{}, api, q, accept)
		if err := a.Handle(context.Background(), e); err != nil {
			t.Fatalf("deterministic invalid content was returned to Feishu: %v", err)
		}
		if api.downloads != 0 || q.puts != 0 || accept.calls != 0 {
			t.Fatal("ignored content caused a side effect")
		}
	}
}

func TestPostAuthenticatesBeforeParse(t *testing.T) {
	e := textEvent()
	e.SenderOpenID = "attacker"
	e.MessageType = "post"
	e.Content = []byte(`{"title":"secret","content":[[{"tag":"text","text":"secret"}]]}`)
	accept := &fakeAcceptor{}
	a := newTestAdapter(t, &fakeConnection{}, &fakeAPI{}, &fakeQuarantine{}, accept)
	if err := a.Handle(context.Background(), e); !errors.Is(err, ErrNotPaired) {
		t.Fatalf("got %v", err)
	}
	if accept.calls != 0 {
		t.Fatal("unpaired post reached accept")
	}
}

func TestOversizeUTF8TextIsReplacedAtomically(t *testing.T) {
	e := textEvent()
	e.Content = []byte(`{"text":"` + strings.Repeat("界", 9000) + `"}`)
	accept := &fakeAcceptor{}
	a := newTestAdapter(t, &fakeConnection{}, &fakeAPI{}, &fakeQuarantine{}, accept)
	if err := a.Handle(context.Background(), e); err != nil {
		t.Fatal(err)
	}
	if string(accept.in.Payload) != adapters.OversizeTextNotice {
		t.Fatal("oversize UTF-8 text was retained or silently truncated")
	}
}

func deliveryJob() model.Job {
	return model.Job{
		ID:       "job",
		Platform: Platform,
		Result:   []byte(" answer "),
		DeliveryTarget: []byte(
			`{"account":"bot-account","conversation":"chat","topic":"topic","reply_to":"message"}`,
		),
	}
}

func TestDeliverySendsDirectlyToConversationWithJobIdempotencyKey(t *testing.T) {
	api := &fakeAPI{outcome: ReplyOutcome{Submitted: true, Acknowledged: true}}
	d, err := NewDelivery(api, "bot-account", 100)
	if err != nil {
		t.Fatal(err)
	}
	if err := d.Send(context.Background(), deliveryJob()); err != nil {
		t.Fatal(err)
	}
	if api.replies != 1 || api.conversation != "chat" || api.text != "answer" || api.key != "job" {
		t.Fatal("wrong Feishu direct-send arguments")
	}
}

func TestDeliveryErrorClassification(t *testing.T) {
	cases := []struct {
		name      string
		job       model.Job
		outcome   ReplyOutcome
		apiErr    error
		uncertain bool
		permanent bool
	}{
		{"certified pre-submit retryable", deliveryJob(), ReplyOutcome{}, errors.New("offline"), false, false},
		{"submitted ack lost", deliveryJob(), ReplyOutcome{Submitted: true}, errors.New("timeout"), true, false},
		{"missing positive ack", deliveryJob(), ReplyOutcome{Submitted: true}, nil, true, false},
		{"wrong account terminal", func() model.Job {
			j := deliveryJob()
			j.DeliveryTarget = []byte(`{"account":"other","conversation":"chat","reply_to":"message"}`)
			return j
		}(), ReplyOutcome{}, nil, true, true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			api := &fakeAPI{outcome: tc.outcome, replyErr: tc.apiErr}
			d, _ := NewDelivery(api, "bot-account", 100)
			err := d.Send(context.Background(), tc.job)
			if err == nil {
				t.Fatal("delivery failure accepted")
			}
			var uncertain *model.DeliveryUncertainError
			if errors.As(err, &uncertain) != tc.uncertain {
				t.Fatalf("wrong uncertainty classification: %v", err)
			}
			var permanent *PermanentDeliveryError
			if errors.As(err, &permanent) != tc.permanent {
				t.Fatalf("wrong permanent classification: %v", err)
			}
		})
	}
}

func TestDeliveryRejectsArbitraryPlatformAndTruncatesUTF8(t *testing.T) {
	api := &fakeAPI{outcome: ReplyOutcome{Submitted: true, Acknowledged: true}}
	d, _ := NewDelivery(api, "bot-account", 5)
	j := deliveryJob()
	j.Platform = "telegram"
	if err := d.Send(context.Background(), j); err == nil || api.replies != 0 {
		t.Fatal("cross-platform outbox accepted")
	}
	j = deliveryJob()
	j.Result = []byte("界界界")
	if err := d.Send(context.Background(), j); err != nil {
		t.Fatal(err)
	}
	if api.text != "界" {
		t.Fatalf("unexpected truncated reply %q", api.text)
	}
}

func TestAdapterDoesNotRequireFilesystemOrCredentials(t *testing.T) {
	// A guard against accidental SDK/config coupling: construction and text
	// handling work with pure injected fakes and no environment variables.
	old := os.Getenv("FEISHU_APP_SECRET")
	t.Cleanup(func() { _ = os.Setenv("FEISHU_APP_SECRET", old) })
	_ = os.Unsetenv("FEISHU_APP_SECRET")
	accept := &fakeAcceptor{}
	a := newTestAdapter(t, &fakeConnection{}, &fakeAPI{}, &fakeQuarantine{}, accept)
	if err := a.Handle(context.Background(), textEvent()); err != nil {
		t.Fatal(err)
	}
}
