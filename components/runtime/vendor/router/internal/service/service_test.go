package service

import (
	"bufio"
	"codex-persona-router/internal/activity"
	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/health"
	"codex-persona-router/internal/mainhistory"
	"codex-persona-router/internal/model"
	"codex-persona-router/internal/router"
	"codex-persona-router/internal/store"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

type fakeAdapter struct {
	accepted  chan struct{}
	delivered chan struct{}
}

func TestProductionDrainTimeoutIsBoundedForLongTurns(t *testing.T) {
	if DefaultDrainTimeout != 120*time.Second {
		t.Fatal("production drain timeout drifted")
	}
}

func TestReadinessWaitsForCanonicalProbeAndRecovers(t *testing.T) {
	base, err := os.MkdirTemp("/tmp", "router-probe-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(base)
	state := filepath.Join(base, "state")
	os.Mkdir(state, 0700)
	st, err := store.Open(filepath.Join(state, "router.db"), "p", make([]byte, 32))
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()
	if err := st.Bootstrap("main", []store.OwnerBinding{{Platform: "fake", Account: "a", Owner: "owner"}}, []store.EndpointBinding{{Platform: "fake", Account: "a", Conversation: "c"}}); err != nil {
		t.Fatal(err)
	}
	adapter := &fakeAdapter{accepted: make(chan struct{}), delivered: make(chan struct{})}
	mux, _ := NewDeliveryMux([]Adapter{adapter})
	r := router.New(st, fakeCodex{}, mux, "worker", 1)
	h := health.New(filepath.Join(state, "health.sock"), st.Counts)
	var probes atomic.Int32
	svc := &Service{Router: r, Health: h, Adapters: []Adapter{adapter}, Probe: func(context.Context) error {
		if probes.Add(1) < 3 {
			return errors.New("synthetic unavailable")
		}
		return nil
	}}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- svc.Run(ctx) }()
	select {
	case <-adapter.accepted:
	case <-time.After(time.Second):
		t.Fatal("service did not recover after canonical probe")
	}
	if probes.Load() != 3 {
		t.Fatal("probe backoff/recovery count unexpected")
	}
	cancel()
	if err := <-done; err != nil {
		t.Fatal(err)
	}
}

func (f *fakeAdapter) Platform() string { return "fake" }
func (f *fakeAdapter) Run(ctx context.Context, accept AcceptFunc) error {
	_, err := accept(model.Inbound{Platform: "fake", Account: "a", Owner: "owner", Conversation: "c", EventKey: "e", Payload: []byte("x"), DeliveryTarget: []byte("target")})
	if err != nil {
		return err
	}
	close(f.accepted)
	<-ctx.Done()
	return ctx.Err()
}
func (f *fakeAdapter) Deliver(context.Context, model.Job) error {
	select {
	case <-f.delivered:
	default:
		close(f.delivered)
	}
	return nil
}

type fakeCodex struct{}

func (fakeCodex) Turn(_ context.Context, _, _, _ string, _ []byte, _ []string, started func(string) error) (string, []byte, error) {
	if err := started("turn"); err != nil {
		return "", nil, err
	}
	return "turn", []byte("reply"), nil
}
func TestServiceLifecycleAssembly(t *testing.T) {
	base, err := os.MkdirTemp("/tmp", "router-service-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(base)
	state := filepath.Join(base, "state")
	os.Mkdir(state, 0700)
	st, err := store.Open(filepath.Join(state, "router.db"), "p", make([]byte, 32))
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()
	if err := st.Bootstrap("main", []store.OwnerBinding{{Platform: "fake", Account: "a", Owner: "owner"}}, []store.EndpointBinding{{Platform: "fake", Account: "a", Conversation: "c"}}); err != nil {
		t.Fatal(err)
	}
	adapter := &fakeAdapter{accepted: make(chan struct{}), delivered: make(chan struct{})}
	mux, _ := NewDeliveryMux([]Adapter{adapter})
	r := router.New(st, fakeCodex{}, mux, "worker", 1)
	socket := filepath.Join(base, "health", "h.sock")
	h := health.New(socket, st.Counts)
	historySocket := filepath.Join(base, "history", "history.sock")
	history := mainhistory.New(historySocket, st)
	svc := &Service{Router: r, Health: h, History: history, Adapters: []Adapter{adapter}}
	ctx, cancel := context.WithCancel(context.Background())
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		if err := svc.Run(ctx); err != nil {
			t.Errorf("service: %v", err)
		}
	}()
	select {
	case <-adapter.accepted:
	case <-time.After(time.Second):
		t.Fatal("adapter did not start")
	}
	connection, err := net.Dial("unix", historySocket)
	if err != nil {
		t.Fatalf("history endpoint did not start: %v", err)
	}
	from := time.Now().UnixNano()
	to := from + int64(time.Second)
	if _, err := fmt.Fprintf(connection, `{"schema":"codex.router.main-epoch-history.request","version":1,"from_unix_ns":"%d","to_unix_ns":"%d"}`+"\n", from, to); err != nil {
		t.Fatal(err)
	}
	line, err := bufio.NewReader(connection).ReadBytes('\n')
	_ = connection.Close()
	if err != nil {
		t.Fatal(err)
	}
	var historyResponse map[string]any
	if err := json.Unmarshal(line, &historyResponse); err != nil || historyResponse["status"] != "ok" {
		t.Fatalf("history endpoint not ready: %s err=%v", line, err)
	}
	select {
	case <-adapter.delivered:
	case <-time.After(2 * time.Second):
		t.Fatal("outbox not delivered")
	}
	cancel()
	wg.Wait()
	if _, err := os.Lstat(historySocket); !os.IsNotExist(err) {
		t.Fatal("history socket retained after service stop")
	}
}

type drainAdapter struct {
	platform      string
	accepted      chan model.Job
	intakeStopped chan error
	delivered     chan struct{}
}

func (a *drainAdapter) Platform() string { return a.platform }
func (a *drainAdapter) Run(ctx context.Context, accept AcceptFunc) error {
	job, err := accept(model.Inbound{
		Platform: a.platform, Account: "a", Owner: "owner", Conversation: "c",
		EventKey: "first", Payload: []byte("work"), DeliveryTarget: []byte("target"),
	})
	if err != nil {
		return err
	}
	a.accepted <- job
	<-ctx.Done()
	_, stoppedErr := accept(model.Inbound{
		Platform: a.platform, Account: "a", Owner: "owner", Conversation: "c",
		EventKey: "after-drain", Payload: []byte("new"), DeliveryTarget: []byte("target"),
	})
	a.intakeStopped <- stoppedErr
	return ctx.Err()
}
func (a *drainAdapter) Deliver(context.Context, model.Job) error {
	select {
	case <-a.delivered:
	default:
		close(a.delivered)
	}
	return nil
}

type blockingCodex struct {
	started chan struct{}
	release chan struct{}
	calls   atomic.Int32
}

func (c *blockingCodex) Turn(ctx context.Context, _, _, _ string, _ []byte, _ []string, started func(string) error) (string, []byte, error) {
	c.calls.Add(1)
	if err := started("turn"); err != nil {
		return "", nil, err
	}
	select {
	case <-c.started:
	default:
		close(c.started)
	}
	select {
	case <-c.release:
		return "turn", []byte("reply"), nil
	case <-ctx.Done():
		return "turn", nil, ctx.Err()
	}
}

type drainReaction struct {
	created chan struct{}
	cleared chan struct{}
	once    sync.Once
}

func (r *drainReaction) CreateReaction(context.Context, []byte) ([]byte, error) {
	select {
	case <-r.created:
	default:
		close(r.created)
	}
	return []byte("reaction"), nil
}
func (r *drainReaction) DeleteReaction(context.Context, []byte, []byte) error {
	r.once.Do(func() { close(r.cleared) })
	return nil
}
func (r *drainReaction) FindOwnReaction(context.Context, []byte) ([]byte, bool, error) {
	return nil, false, nil
}

func drainFixture(t *testing.T, timeout time.Duration) (*store.Store, *drainAdapter, *blockingCodex, *drainReaction, *Service, context.Context, context.CancelFunc) {
	t.Helper()
	base, err := os.MkdirTemp("/tmp", "router-drain-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(base) })
	state := filepath.Join(base, "state")
	if err := os.Mkdir(state, 0700); err != nil {
		t.Fatal(err)
	}
	st, err := store.Open(filepath.Join(state, "router.db"), "p", make([]byte, 32))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { st.Close() })
	if err := st.Bootstrap("main", []store.OwnerBinding{{
		Platform: "feishu", Account: "a", Owner: "owner",
	}}, []store.EndpointBinding{{
		Platform: "feishu", Account: "a", Conversation: "c",
	}}); err != nil {
		t.Fatal(err)
	}
	adapter := &drainAdapter{
		platform: "feishu", accepted: make(chan model.Job, 1),
		intakeStopped: make(chan error, 1), delivered: make(chan struct{}),
	}
	codex := &blockingCodex{started: make(chan struct{}), release: make(chan struct{})}
	reaction := &drainReaction{created: make(chan struct{}), cleared: make(chan struct{})}
	mux, err := NewDeliveryMux([]Adapter{adapter})
	if err != nil {
		t.Fatal(err)
	}
	core := router.New(st, codex, mux, "worker", 1)
	core.SetActivity(&activity.Manager{
		Store: st, Feishu: reaction, Tick: 5 * time.Millisecond,
		CallTimeout: 20 * time.Millisecond, GracefulStopBudget: 100 * time.Millisecond,
	}, "feishu")
	h := health.New(filepath.Join(state, "health.sock"), st.Counts)
	svc := &Service{
		Router: core, Health: h, Adapters: []Adapter{adapter},
		DrainTimeout: timeout, DrainPoll: 5 * time.Millisecond,
	}
	ctx, cancel := context.WithCancel(context.Background())
	return st, adapter, codex, reaction, svc, ctx, cancel
}

func TestGracefulDrainStopsIntakeClearsActivityAndDeliversActiveWork(t *testing.T) {
	st, adapter, codex, reaction, svc, ctx, cancel := drainFixture(t, time.Second)
	done := make(chan error, 1)
	go func() { done <- svc.Run(ctx) }()
	var job model.Job
	select {
	case job = <-adapter.accepted:
	case err := <-done:
		t.Fatalf("service exited before accepting drain work: %v", err)
	case <-time.After(time.Second):
		t.Fatal("drain fixture did not accept work")
	}
	select {
	case <-codex.started:
	case <-time.After(time.Second):
		t.Fatal("Codex work did not start")
	}
	select {
	case <-reaction.created:
	case <-time.After(time.Second):
		t.Fatal("activity did not start")
	}
	cancel()
	select {
	case err := <-adapter.intakeStopped:
		if err == nil {
			t.Fatal("intake accepted work after drain")
		}
	case <-time.After(time.Second):
		t.Fatal("platform intake did not stop")
	}
	select {
	case <-reaction.cleared:
	case <-time.After(300 * time.Millisecond):
		t.Fatal("activity did not clear promptly")
	}
	select {
	case err := <-done:
		t.Fatalf("service exited before active work completed: %v", err)
	case <-time.After(30 * time.Millisecond):
	}
	close(codex.release)
	select {
	case <-adapter.delivered:
	case <-time.After(time.Second):
		t.Fatal("outbox did not deliver during drain")
	}
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("service did not exit after drain completed")
	}
	got, err := st.Job(job.ID)
	if err != nil || got.State != model.Delivered {
		t.Fatalf("drained job state=%s err=%v", got.State, err)
	}
	if codex.calls.Load() != 1 {
		t.Fatal("drain duplicated Codex submission")
	}
	if count, err := st.ActiveActivityCount(); err != nil || count != 0 {
		t.Fatalf("terminal drain activity retained: count=%d err=%v", count, err)
	}
}

func TestGracefulDrainDeadlinePreservesUncertaintyWithoutDuplicate(t *testing.T) {
	st, adapter, codex, reaction, svc, ctx, cancel := drainFixture(t, 60*time.Millisecond)
	done := make(chan error, 1)
	go func() { done <- svc.Run(ctx) }()
	var job model.Job
	select {
	case job = <-adapter.accepted:
	case err := <-done:
		t.Fatalf("service exited before accepting deadline work: %v", err)
	case <-time.After(time.Second):
		t.Fatal("drain fixture did not accept work")
	}
	select {
	case <-codex.started:
	case <-time.After(time.Second):
		t.Fatal("Codex work did not start")
	}
	select {
	case <-reaction.created:
	case <-time.After(time.Second):
		t.Fatal("activity did not start")
	}
	cancel()
	select {
	case <-reaction.cleared:
	case <-time.After(300 * time.Millisecond):
		t.Fatal("deadline drain did not clear activity")
	}
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("deadline drain did not exit")
	}
	got, err := st.Job(job.ID)
	if err != nil || got.State != model.UncertainPostSubmit {
		t.Fatalf("deadline state=%s err=%v", got.State, err)
	}
	if codex.calls.Load() != 1 {
		t.Fatal("deadline drain duplicated submission")
	}
	if _, err := st.Acquire("other-worker", time.Minute); !errors.Is(err, model.ErrNoWork) {
		t.Fatal("uncertain work became retryable")
	}
	records, err := st.Activities()
	if err != nil || len(records) != 1 || records[0].State != "pending" ||
		len(records[0].ReactionID) != 0 || !records[0].RecoverableTerminal {
		t.Fatal("uncertain drain activity was not safely paused")
	}
}

type canonicalDrainServer struct {
	started chan struct{}
	release chan struct{}
	once    sync.Once
	starts  atomic.Int32
}

func startCanonicalDrainServer(t *testing.T, home string) *canonicalDrainServer {
	t.Helper()
	socket := filepath.Join(home, "app-server-control", "app-server-control.sock")
	if err := os.MkdirAll(filepath.Dir(socket), 0700); err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("unix", socket)
	if err != nil {
		t.Fatal(err)
	}
	fake := &canonicalDrainServer{started: make(chan struct{}), release: make(chan struct{})}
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
		fake.starts.Add(1)
		requestID := int(request["id"].(float64))
		turnID, threadID := "drain-turn", request["params"].(map[string]any)["threadId"].(string)
		_ = conn.WriteJSON(map[string]any{"id": requestID, "result": map[string]any{
			"turn": map[string]any{"id": turnID},
		}})
		fake.once.Do(func() { close(fake.started) })
		<-fake.release
		_ = conn.WriteJSON(map[string]any{"method": "item/completed", "params": map[string]any{
			"threadId": threadID, "turnId": turnID,
			"item": map[string]any{"type": "agentMessage", "text": "drained reply"},
		}})
		_ = conn.WriteJSON(map[string]any{"method": "turn/completed", "params": map[string]any{
			"threadId": threadID, "turn": map[string]any{"id": turnID},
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
	t.Cleanup(func() {
		select {
		case <-fake.release:
		default:
			close(fake.release)
		}
		_ = server.Close()
		_ = listener.Close()
	})
	return fake
}

func realClientDrainFixture(t *testing.T, timeout time.Duration) (*store.Store, *drainAdapter, *codexapp.Client, *canonicalDrainServer, *Service, context.Context, context.CancelFunc) {
	t.Helper()
	base, err := os.MkdirTemp("/tmp", "router-real-client-drain-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(base) })
	state, home := filepath.Join(base, "state"), filepath.Join(base, "home")
	if err := os.MkdirAll(state, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(home, 0700); err != nil {
		t.Fatal(err)
	}
	fake := startCanonicalDrainServer(t, home)
	st, err := store.Open(filepath.Join(state, "router.db"), "p", make([]byte, 32))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { st.Close() })
	if err := st.Bootstrap("main", []store.OwnerBinding{{
		Platform: "feishu", Account: "a", Owner: "owner",
	}}, []store.EndpointBinding{{
		Platform: "feishu", Account: "a", Conversation: "c",
	}}); err != nil {
		t.Fatal(err)
	}
	adapter := &drainAdapter{
		platform: "feishu", accepted: make(chan model.Job, 1),
		intakeStopped: make(chan error, 1), delivered: make(chan struct{}),
	}
	client, err := codexapp.New(context.Background(), codexapp.Config{
		CodexHome: home, Workspace: home, ResponseTimeout: time.Minute,
		PermissionProfile: "persona-standard", MainApprovalPolicy: "on-request",
		PlatformApprovalPolicy: "never",
	})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(client.Close)
	mux, err := NewDeliveryMux([]Adapter{adapter})
	if err != nil {
		t.Fatal(err)
	}
	core := router.New(st, client, mux, "worker", 1)
	healthServer := health.New(filepath.Join(state, "health.sock"), st.Counts)
	svc := &Service{
		Router: core, Health: healthServer, Adapters: []Adapter{adapter}, Probe: client.Probe,
		DrainTimeout: timeout, DrainPoll: 5 * time.Millisecond,
	}
	ctx, cancel := context.WithCancel(context.Background())
	return st, adapter, client, fake, svc, ctx, cancel
}

func TestRealCodexClientSurvivesOuterSignalAndDeliversWithinDrain(t *testing.T) {
	st, adapter, _, fake, svc, ctx, cancel := realClientDrainFixture(t, time.Second)
	done := make(chan error, 1)
	go func() { done <- svc.Run(ctx) }()
	var job model.Job
	select {
	case job = <-adapter.accepted:
	case <-time.After(time.Second):
		t.Fatal("real-client drain did not accept work")
	}
	select {
	case <-fake.started:
	case <-time.After(time.Second):
		t.Fatal("real canonical Turn did not start")
	}
	cancel()
	select {
	case err := <-done:
		t.Fatalf("service exited before real canonical completion: %v", err)
	case <-time.After(30 * time.Millisecond):
	}
	close(fake.release)
	select {
	case <-adapter.delivered:
	case <-time.After(time.Second):
		t.Fatal("real canonical reply was not delivered during drain")
	}
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("real-client drain did not exit after delivery")
	}
	got, err := st.Job(job.ID)
	if err != nil || got.State != model.Delivered || fake.starts.Load() != 1 {
		t.Fatalf("real-client drained state=%s starts=%d err=%v", got.State, fake.starts.Load(), err)
	}
}

func TestRealCodexClientDeadlineBecomesUncertainAndExitsPromptly(t *testing.T) {
	st, adapter, _, fake, svc, ctx, cancel := realClientDrainFixture(t, 60*time.Millisecond)
	done := make(chan error, 1)
	go func() { done <- svc.Run(ctx) }()
	var job model.Job
	select {
	case job = <-adapter.accepted:
	case <-time.After(time.Second):
		t.Fatal("real-client deadline did not accept work")
	}
	select {
	case <-fake.started:
	case <-time.After(time.Second):
		t.Fatal("real canonical deadline Turn did not start")
	}
	started := time.Now()
	cancel()
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(300 * time.Millisecond):
		t.Fatal("real canonical Turn ignored the Service work deadline")
	}
	if elapsed := time.Since(started); elapsed >= 300*time.Millisecond {
		t.Fatalf("real-client deadline exit latency=%s", elapsed)
	}
	got, err := st.Job(job.ID)
	if err != nil || got.State != model.UncertainPostSubmit || fake.starts.Load() != 1 {
		t.Fatalf("real-client deadline state=%s starts=%d err=%v", got.State, fake.starts.Load(), err)
	}
	if _, err := st.Acquire("second-worker", time.Minute); !errors.Is(err, model.ErrNoWork) {
		t.Fatal("real-client uncertain work became retryable")
	}
}
