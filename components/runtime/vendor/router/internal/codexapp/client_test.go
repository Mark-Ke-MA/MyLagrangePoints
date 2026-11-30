package codexapp

import (
	"codex-persona-router/internal/model"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

type recordingExternal struct {
	mu        sync.Mutex
	started   []string
	completed []string
}

type recordingLifecycle struct {
	connected int
	archived  []string
	statuses  []string
}

func testClientConfig(home, workspace string) Config {
	return Config{
		CodexHome: home, Workspace: workspace,
		PermissionProfile:  "persona-standard",
		MainApprovalPolicy: "on-request", PlatformApprovalPolicy: "never",
	}
}

func (r *recordingLifecycle) Connected()                 { r.connected++ }
func (r *recordingLifecycle) Archived(id string)         { r.archived = append(r.archived, id) }
func (r *recordingLifecycle) StatusChanged(id, s string) { r.statuses = append(r.statuses, id+":"+s) }

func (r *recordingExternal) Started(_, turnID string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.started = append(r.started, turnID)
}
func (r *recordingExternal) Completed(_, turnID string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.completed = append(r.completed, turnID)
}

func TestCanonicalSocketIsPersonaHomeScoped(t *testing.T) {
	home := filepath.Join(t.TempDir(), "home")
	c, err := New(context.Background(), testClientConfig(home, filepath.Join(t.TempDir(), "workspace")))
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	want := filepath.Join(home, "app-server-control", "app-server-control.sock")
	if c.socketPath() != want {
		t.Fatalf("got %q", c.socketPath())
	}
}

func TestConnectRejectsNonSocketSymlinkAndBroadSocketParent(t *testing.T) {
	for _, scenario := range []string{"regular", "symlink", "broad-parent"} {
		t.Run(scenario, func(t *testing.T) {
			home, err := os.MkdirTemp("/tmp", "ca-")
			if err != nil {
				t.Fatal(err)
			}
			defer os.RemoveAll(home)
			if err := os.Chmod(home, 0700); err != nil {
				t.Fatal(err)
			}
			controlDir := filepath.Join(home, "app-server-control")
			if err := os.Mkdir(controlDir, 0700); err != nil {
				t.Fatal(err)
			}
			socket := filepath.Join(controlDir, "app-server-control.sock")
			switch scenario {
			case "regular":
				if err := os.WriteFile(socket, nil, 0600); err != nil {
					t.Fatal(err)
				}
			case "symlink":
				target := filepath.Join(home, "target")
				if err := os.WriteFile(target, nil, 0600); err != nil {
					t.Fatal(err)
				}
				if err := os.Symlink(target, socket); err != nil {
					t.Fatal(err)
				}
			case "broad-parent":
				listener, err := net.Listen("unix", socket)
				if err != nil {
					t.Fatal(err)
				}
				defer listener.Close()
				if err := os.Chmod(controlDir, 0755); err != nil {
					t.Fatal(err)
				}
			}
			client, err := New(context.Background(), testClientConfig(home, home))
			if err != nil {
				t.Fatal(err)
			}
			defer client.Close()
			if err := client.connect(); err == nil {
				t.Fatalf("%s canonical endpoint accepted", scenario)
			}
		})
	}
}

func TestCompletionRequiresBothIDs(t *testing.T) {
	m := rpcMessage{Method: "item/completed", Params: []byte(`{"ThreadID":"t","TurnID":"u","Item":{"Type":"agentMessage","Text":"ok"}}`)}
	if got := completedAgentText(m, "other", "u"); got != "" {
		t.Fatal("accepted wrong thread")
	}
	if got := completedAgentText(m, "t", "other"); got != "" {
		t.Fatal("accepted wrong turn")
	}
	if got := completedAgentText(m, "t", "u"); got != "ok" {
		t.Fatalf("%q", got)
	}
}

func TestServerInitiatedRequestCannotCollideWithClientResponseID(t *testing.T) {
	serverRequest := rpcMessage{
		ID:     json.RawMessage(`1`),
		Method: "item/fileChange/requestApproval",
		Params: json.RawMessage(`{}`),
	}
	if id, ok := responseID(serverRequest); ok {
		t.Fatalf("server request was misclassified as client response id=%d", id)
	}
	for _, response := range []rpcMessage{
		{ID: json.RawMessage(`1`), Result: json.RawMessage(`null`)},
		{ID: json.RawMessage(`1`), Error: json.RawMessage(`{"code":-32600,"message":"invalid"}`)},
	} {
		if id, ok := responseID(response); !ok || id != 1 {
			t.Fatalf("valid client response rejected: id=%d ok=%t", id, ok)
		}
	}
}

func TestFileChangeApprovalsFailClosedWithoutAffectingOtherApprovals(t *testing.T) {
	c, err := New(context.Background(), testClientConfig("/private/home", "/private/work"))
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	var writes []map[string]any
	state := &connectionState{
		messages: make(chan rpcMessage, 1), readErr: make(chan error, 1), generation: 1,
		writeJSON: func(value any) error {
			response, ok := value.(map[string]any)
			if !ok {
				t.Fatal("invalid decline response type")
			}
			writes = append(writes, response)
			return nil
		},
	}
	c.transport, c.generation = state, 1

	for _, method := range []string{
		"item/commandExecution/requestApproval",
		"item/permissions/requestApproval",
	} {
		handled, err := c.handleServerRequest(state, rpcMessage{ID: json.RawMessage(`8`), Method: method, Params: json.RawMessage(`{}`)})
		if err != nil || !handled {
			t.Fatalf("non-file approval handling drift: handled=%t err=%v", handled, err)
		}
	}
	if len(writes) != 0 {
		t.Fatal("Router responded to an owner-reviewed non-file approval")
	}

	request := rpcMessage{
		ID: json.RawMessage(`9`), Method: "item/fileChange/requestApproval",
		Params: json.RawMessage(`{"threadId":"thread","turnId":"turn","itemId":"item"}`),
	}
	handled, err := c.handleServerRequest(state, request)
	if err != nil || !handled {
		t.Fatalf("file approval was not declined: handled=%t err=%v", handled, err)
	}
	if len(writes) != 1 {
		t.Fatalf("got %d file approval responses", len(writes))
	}
	result, ok := writes[0]["result"].(map[string]string)
	if !ok || result["decision"] != "decline" {
		t.Fatalf("unsafe file approval decision: %#v", writes[0])
	}
	if id, ok := writes[0]["id"].(json.RawMessage); !ok || string(id) != "9" {
		t.Fatal("file approval response lost the exact request id")
	}
	c.transport = nil
}

func TestMalformedFileChangeApprovalFailsConnectionClosed(t *testing.T) {
	c, err := New(context.Background(), testClientConfig("/private/home", "/private/work"))
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	state := &connectionState{messages: make(chan rpcMessage, 1), readErr: make(chan error, 1), generation: 1, writeJSON: func(any) error {
		t.Fatal("malformed request reached writer")
		return nil
	}}
	c.transport, c.generation = state, 1
	handled, err := c.handleServerRequest(state, rpcMessage{
		ID: json.RawMessage(`10`), Method: "item/fileChange/requestApproval", Params: json.RawMessage(`{"threadId":"thread"}`),
	})
	if !handled || err == nil {
		t.Fatalf("malformed file approval did not fail closed: handled=%t err=%v", handled, err)
	}
	c.transport = nil
}

func TestCanonicalWritesAreSerializedWithAutomaticDeclines(t *testing.T) {
	c, err := New(context.Background(), testClientConfig("/private/home", "/private/work"))
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	var active, maximum int32
	state := &connectionState{writeJSON: func(any) error {
		current := atomic.AddInt32(&active, 1)
		for {
			observed := atomic.LoadInt32(&maximum)
			if current <= observed || atomic.CompareAndSwapInt32(&maximum, observed, current) {
				break
			}
		}
		time.Sleep(time.Millisecond)
		atomic.AddInt32(&active, -1)
		return nil
	}}
	c.transport = state
	var group sync.WaitGroup
	for i := 0; i < 16; i++ {
		group.Add(1)
		go func() {
			defer group.Done()
			if err := c.writeState(state, map[string]any{"result": nil}); err != nil {
				t.Error(err)
			}
		}()
	}
	group.Wait()
	if maximum != 1 {
		t.Fatalf("concurrent websocket writers observed: %d", maximum)
	}
	c.transport = nil
}

func TestLifecycleNotificationsAreForwardedWithoutEnteringTurnQueue(t *testing.T) {
	lifecycle := &recordingLifecycle{}
	cfg := testClientConfig("/private/home", "/private/work")
	cfg.Lifecycle = lifecycle
	c, err := New(context.Background(), cfg)
	if err != nil {
		t.Fatal(err)
	}
	if c.classifyNotification(rpcMessage{Method: "thread/archived", Params: []byte(`{"threadId":"protected"}`)}) {
		t.Fatal("archive lifecycle entered turn queue")
	}
	if c.classifyNotification(rpcMessage{Method: "thread/status/changed", Params: []byte(`{"threadId":"protected","status":{"type":"idle"}}`)}) {
		t.Fatal("status lifecycle entered turn queue")
	}
	if len(lifecycle.archived) != 1 || len(lifecycle.statuses) != 1 {
		t.Fatal("lifecycle notification was not forwarded")
	}
}

func TestFreshThreadRequestHasNoForkOrHistoryInputAndExactPolicy(t *testing.T) {
	params := freshThreadParams(Config{
		Workspace: "/private/work", PermissionProfile: "persona-standard",
		MainApprovalPolicy: "on-request", PlatformApprovalPolicy: "never",
		RuntimeWorkspaceRoots: []string{"/private/work", "/private/tool"},
		DefaultMainModel:      "gpt-5.6-terra", DefaultMainEffort: "low",
		DefaultMainServiceTier: "default",
	}, "project-test")
	if params["projectId"] != "project-test" {
		t.Fatal("project assignment missing")
	}
	for _, forbidden := range []string{"threadId", "lastTurnId", "forkedFromId", "history", "input"} {
		if _, ok := params[forbidden]; ok {
			t.Fatalf("fresh thread request carried %s", forbidden)
		}
	}
	if params["approvalPolicy"] != "on-request" || params["permissions"] != "persona-standard" ||
		params["cwd"] != "/private/work" || params["serviceName"] != "codex_main_control" {
		t.Fatal("fresh thread request policy drift")
	}
	if params["model"] != "gpt-5.6-terra" || params["effort"] != "low" ||
		params["serviceTier"] != "default" {
		t.Fatal("fresh thread default execution profile drift")
	}
	if _, present := params["developerInstructions"]; present {
		t.Fatal("one-turn initialization leaked into persistent thread instructions")
	}
	roots, ok := params["runtimeWorkspaceRoots"].([]string)
	if !ok || len(roots) != 2 {
		t.Fatal("fresh thread runtime roots missing")
	}
}

func TestFreshInitializationHistoryMustBeExactAndHidden(t *testing.T) {
	valid := []byte(`{"thread":{"id":"new","turns":[{"status":"completed","items":[{"type":"agentMessage","text":"Hello. What shall we work on?"}]}]}}`)
	if state, err := parseFreshInitializationState(valid, "new"); err != nil || state != FreshInitializationComplete {
		t.Fatalf("valid initialization rejected: state=%q err=%v", state, err)
	}
	inProgress := []byte(`{"thread":{"id":"new","turns":[{"status":"inProgress","items":[]}]}}`)
	if state, err := parseFreshInitializationState(inProgress, "new"); err != nil || state != FreshInitializationInProgress {
		t.Fatalf("in-progress initialization misclassified: state=%q err=%v", state, err)
	}
	for _, raw := range [][]byte{
		[]byte(`{"thread":{"id":"new","turns":[{"status":"completed","items":[{"type":"userMessage"},{"type":"agentMessage","text":"Hello."}]}]}}`),
		[]byte(`{"thread":{"id":"new","turns":[{"status":"completed","items":[{"type":"agentMessage","text":""}]}]}}`),
		[]byte(`{"thread":{"id":"new","turns":[{"status":"completed","items":[{"type":"agentMessage","text":""},{"type":"agentMessage","text":"Hello."}]}]}}`),
		[]byte(`{"thread":{"id":"new","turns":[{"status":"completed","items":[{"type":"agentMessage","text":"one"},{"type":"agentMessage","text":"two"}]}]}}`),
		[]byte(`{"thread":{"id":"new","turns":[{"status":"failed","items":[]}]}}`),
		[]byte(`{"thread":{"id":"new","turns":[{"status":"completed","items":[]},{"status":"completed","items":[]}]}}`),
	} {
		if state, err := parseFreshInitializationState(raw, "new"); err != nil || state != FreshInitializationInvalid {
			t.Fatalf("invalid initialization accepted: state=%q err=%v", state, err)
		}
	}
}

func TestFreshInitializationUsesEmptyInputAndOneTurnApplicationContext(t *testing.T) {
	params := freshInitializationParams(Config{
		Workspace: "/private/work", PermissionProfile: "persona-standard",
		MainApprovalPolicy: "on-request", PlatformApprovalPolicy: "never",
		RuntimeWorkspaceRoots: []string{"/private/work"},
		DefaultMainModel:      "gpt-5.6-terra", DefaultMainEffort: "low",
		DefaultMainServiceTier: "default",
	}, "new")
	input, ok := params["input"].([]any)
	if !ok || len(input) != 0 {
		t.Fatal("fresh initialization created a visible user input")
	}
	contexts, ok := params["additionalContext"].(map[string]any)
	if !ok || len(contexts) != 1 {
		t.Fatal("fresh initialization context missing or unbounded")
	}
	entry, ok := contexts["main-initialization"].(map[string]string)
	if !ok || entry["kind"] != "application" || entry["value"] != freshInitializationInstruction {
		t.Fatal("fresh initialization application context drift")
	}
	if params["model"] != "gpt-5.6-terra" || params["effort"] != "low" ||
		params["serviceTier"] != "default" {
		t.Fatal("fresh initialization did not preserve main defaults")
	}
	for _, required := range []string{
		"Read the active AGENTS.md", "greet the user briefly in your own voice",
		"ask what they would like to work on", "do not call tools",
	} {
		if !strings.Contains(freshInitializationInstruction, required) {
			t.Fatalf("initialization instruction missing %q", required)
		}
	}
	for _, forbidden := range []string{"test-beta", "Test Beta", "System", "系统员"} {
		if strings.Contains(freshInitializationInstruction, forbidden) {
			t.Fatalf("persona-neutral initialization hard-coded %q", forbidden)
		}
	}
}

func TestMainExecutionDefaultsAreExplicitAndValidated(t *testing.T) {
	if !ValidMainExecutionDefaults("gpt-5.6-terra", "low", "default") {
		t.Fatal("production main defaults rejected")
	}
	for _, invalid := range [][3]string{
		{"", "medium", "default"},
		{"gpt-5.6-terra", "invalid", "default"},
		{"gpt-5.6-terra", "medium", "contains space"},
		{"gpt/unsafe", "medium", "default"},
	} {
		if ValidMainExecutionDefaults(invalid[0], invalid[1], invalid[2]) {
			t.Fatalf("unsafe main defaults accepted: %q", invalid)
		}
	}
	custom := Config{
		DefaultMainModel: "gpt-custom", DefaultMainEffort: "high",
		DefaultMainServiceTier: "fast",
	}
	params := freshThreadParams(custom, "")
	if params["model"] != "gpt-custom" || params["effort"] != "high" ||
		params["serviceTier"] != "fast" {
		t.Fatal("configured main defaults were not applied")
	}
}

func TestFreshThreadResponseMustBeNonForkedRoot(t *testing.T) {
	for _, raw := range []string{
		`{"thread":{"id":"new","sessionId":"root","forkedFromId":"old","ephemeral":false}}`,
		`{"thread":{"id":"new","sessionId":"new","ephemeral":true}}`,
		`{"thread":{"id":"new","sessionId":"other","ephemeral":false}}`,
	} {
		summary, err := parseThreadSummary([]byte(raw))
		if err != nil {
			continue
		}
		if validateFreshSummary(summary, "") == nil {
			t.Fatal("invalid fresh-root response was accepted")
		}
	}
	if err := validateFreshSummary(ThreadSummary{ID: "new", SessionID: "new", Cwd: "/work"}, "/work"); err != nil {
		t.Fatal(err)
	}
	named, err := parseThreadSummary([]byte(`{"thread":{"id":"new","sessionId":"new","name":"main","ephemeral":false}}`))
	if err != nil || named.Name != "main" {
		t.Fatal("user-facing main name was not parsed")
	}
}
func TestFakeDaemonCompletionBeforeRPCResponseIsBuffered(t *testing.T) {
	c, err := New(context.Background(), testClientConfig(filepath.Join(t.TempDir(), "home"), filepath.Join(t.TempDir(), "workspace")))
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	state := &connectionState{messages: make(chan rpcMessage, 2), readErr: make(chan error, 1), generation: 1}
	c.transport, c.generation = state, 1
	state.messages <- rpcMessage{Method: "turn/completed", Params: []byte(`{"threadId":"t","turn":{"id":"u"}}`)}
	state.messages <- rpcMessage{ID: []byte(`7`), Result: []byte(`{}`)}
	if _, err := c.waitID(7, time.Second); err != nil {
		t.Fatal(err)
	}
	got, err := c.next(time.Second)
	if err != nil || got.Method != "turn/completed" {
		t.Fatal("early completion was discarded")
	}
	c.transport = nil
}
func TestStaleReaderCannotPoisonReconnect(t *testing.T) {
	c, err := New(context.Background(), testClientConfig(filepath.Join(t.TempDir(), "home"), filepath.Join(t.TempDir(), "workspace")))
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	old := &connectionState{messages: make(chan rpcMessage, 1), readErr: make(chan error, 1), generation: 1}
	fresh := &connectionState{messages: make(chan rpcMessage, 1), readErr: make(chan error, 1), generation: 2}
	c.transport, c.generation = fresh, 2
	old.readErr <- errors.New("stale disconnect")
	fresh.messages <- rpcMessage{Method: "fresh"}
	got, err := c.next(time.Second)
	if err != nil || got.Method != "fresh" {
		t.Fatalf("stale reader poisoned reconnect: %v", err)
	}
	c.transport = nil
}
func TestPendingBufferOverflowFailsClosed(t *testing.T) {
	cfg := testClientConfig(filepath.Join(t.TempDir(), "home"), filepath.Join(t.TempDir(), "workspace"))
	cfg.MaxPending = 2
	c, err := New(context.Background(), cfg)
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	state := &connectionState{messages: make(chan rpcMessage, 3), readErr: make(chan error, 1), generation: 1}
	c.transport, c.generation = state, 1
	for i := 0; i < 3; i++ {
		state.messages <- rpcMessage{Method: "item/completed"}
	}
	if _, err := c.waitID(99, time.Second); err == nil {
		t.Fatal("event flood was not rejected")
	}
	if len(state.pending) != 2 {
		t.Fatalf("pending grew past limit: %d", len(state.pending))
	}
	c.transport = nil
}
func TestTurnInputIncludesValidatedLocalImages(t *testing.T) {
	root := t.TempDir()
	path := filepath.Join(root, "image.png")
	if err := os.WriteFile(path, []byte("validated upstream"), 0600); err != nil {
		t.Fatal(err)
	}
	input, err := turnInput([]byte("caption"), []string{path})
	if err != nil {
		t.Fatal(err)
	}
	if len(input) != 2 || input[0]["type"] != "text" || input[1]["type"] != "localImage" || input[1]["path"] != path {
		t.Fatalf("%v", input)
	}
	if _, err := turnInput(nil, nil); err == nil {
		t.Fatal("empty turn accepted")
	}
	link := filepath.Join(root, "link")
	if err := os.Symlink(path, link); err != nil {
		t.Fatal(err)
	}
	if _, err := turnInput(nil, []string{link}); err == nil {
		t.Fatal("symlink image accepted")
	}
}
func TestFakeCanonicalDaemonTurnWithEarlyCompletionAndLocalImage(t *testing.T) {
	home, err := os.MkdirTemp("/tmp", "router-codex-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(home)
	socket := filepath.Join(home, "app-server-control", "app-server-control.sock")
	if err := os.MkdirAll(filepath.Dir(socket), 0700); err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("unix", socket)
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	var captured []map[string]string
	var capturedPermission string
	var capturedRoots []string
	var capturedModel, capturedEffort, capturedServiceTier string
	var capturedContext map[string]map[string]string
	var resumePermission string
	var resumeRoots []string
	var platformApproval, restoredApproval string
	external := &recordingExternal{}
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
		if conn.ReadJSON(&request) != nil {
			return
		}
		for i := 0; i < 20; i++ {
			id := fmt.Sprintf("idle-%d", i)
			_ = conn.WriteJSON(map[string]any{"method": "turn/started", "params": map[string]any{"threadId": "thread", "turn": map[string]any{"id": id}}})
			_ = conn.WriteJSON(map[string]any{"method": "turn/completed", "params": map[string]any{"threadId": "thread", "turn": map[string]any{"id": id}}})
		}
		if conn.ReadJSON(&request) != nil {
			return
		}
		resumeParams := request["params"].(map[string]any)
		resumePermission, _ = resumeParams["permissions"].(string)
		resumeRootsRaw, _ := json.Marshal(resumeParams["runtimeWorkspaceRoots"])
		_ = json.Unmarshal(resumeRootsRaw, &resumeRoots)
		resumeID := int(request["id"].(float64))
		_ = conn.WriteJSON(map[string]any{"id": resumeID, "result": map[string]any{
			"model": "gpt-test", "reasoningEffort": "high", "serviceTier": "fast",
			"thread": map[string]any{"status": map[string]any{"type": "idle"}},
		}})
		if conn.ReadJSON(&request) != nil {
			return
		}
		params := request["params"].(map[string]any)
		capturedPermission, _ = params["permissions"].(string)
		platformApproval, _ = params["approvalPolicy"].(string)
		capturedModel, _ = params["model"].(string)
		capturedEffort, _ = params["effort"].(string)
		capturedServiceTier, _ = params["serviceTier"].(string)
		contextRaw, _ := json.Marshal(params["additionalContext"])
		_ = json.Unmarshal(contextRaw, &capturedContext)
		rootsRaw, _ := json.Marshal(params["runtimeWorkspaceRoots"])
		_ = json.Unmarshal(rootsRaw, &capturedRoots)
		encoded, _ := json.Marshal(params["input"])
		_ = json.Unmarshal(encoded, &captured)
		turnID, threadID := "fake-turn", params["threadId"].(string)
		_ = conn.WriteJSON(map[string]any{"method": "turn/started", "params": map[string]any{"threadId": threadID, "turn": map[string]any{"id": "gui-race"}}})
		_ = conn.WriteJSON(map[string]any{"method": "item/completed", "params": map[string]any{"threadId": threadID, "turnId": turnID, "item": map[string]any{"type": "agentMessage", "text": "reply"}}})
		_ = conn.WriteJSON(map[string]any{"method": "turn/completed", "params": map[string]any{"threadId": threadID, "turn": map[string]any{"id": turnID}}})
		requestID := int(request["id"].(float64))
		_ = conn.WriteJSON(map[string]any{"id": requestID, "result": map[string]any{"turn": map[string]any{"id": turnID}}})
		if conn.ReadJSON(&request) != nil {
			return
		}
		restoreParams := request["params"].(map[string]any)
		restoredApproval, _ = restoreParams["approvalPolicy"].(string)
		restoreID := int(request["id"].(float64))
		_ = conn.WriteJSON(map[string]any{"id": restoreID, "result": map[string]any{}})
		// This test exercises completion arriving before the turn/start response,
		// not disconnect classification. Keep the fake daemon connected until
		// the client closes so scheduler load cannot add an unrelated EOF race.
		_, _, _ = conn.ReadMessage()
	})}
	go server.Serve(listener)
	defer server.Close()
	imagePath := filepath.Join(home, "image.png")
	if err := os.WriteFile(imagePath, []byte("upstream-validated"), 0600); err != nil {
		t.Fatal(err)
	}
	cfg := testClientConfig(home, home)
	cfg.ResponseTimeout, cfg.MaxPending, cfg.External = time.Second, 4, external
	client, err := New(context.Background(), cfg)
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	started := false
	turn, reply, err := client.Turn(context.Background(), "thread", "job", "telegram", []byte("caption"), []string{imagePath}, func(id string) error { started = id != ""; return nil })
	if err != nil || turn == "" || string(reply) != "reply" || !started {
		t.Fatalf("turn failed: %v (%v)", err, errors.Unwrap(err))
	}
	if len(captured) != 2 || captured[1]["type"] != "localImage" || captured[1]["path"] != imagePath {
		t.Fatalf("local image missing: %v", captured)
	}
	if capturedPermission != "persona-standard" || platformApproval != "never" ||
		len(capturedRoots) != 1 || capturedRoots[0] != home {
		t.Fatal("fail-safe permission/root policy missing from turn")
	}
	if capturedModel != "gpt-test" || capturedEffort != "high" || capturedServiceTier != "fast" {
		t.Fatal("current main execution profile was not inherited")
	}
	entry := capturedContext[quickTurnContextKey]
	if len(capturedContext) != 1 || entry["kind"] != "application" ||
		entry["value"] != "src=telegram;mode=quick" {
		t.Fatal("trusted quick-turn source context missing")
	}
	if resumePermission != "" || len(resumeRoots) != 0 {
		t.Fatal("platform resume unexpectedly changed sticky permissions")
	}
	if restoredApproval != "on-request" {
		t.Fatal("interactive main approval was not restored after quick turn")
	}
	external.mu.Lock()
	defer external.mu.Unlock()
	if len(external.started) < 21 || external.started[len(external.started)-1] != "gui-race" {
		t.Fatal("idle external flood or GUI race notification was swallowed")
	}
}

func TestQuickTurnContextRejectsUnknownSource(t *testing.T) {
	if _, err := quickTurnContext("codexGUI"); err == nil {
		t.Fatal("native or unknown source was accepted as a bridged turn")
	}
	for _, source := range []string{"telegram", "feishu"} {
		contexts, err := quickTurnContext(source)
		if err != nil {
			t.Fatal(err)
		}
		entry := contexts[quickTurnContextKey].(map[string]string)
		if entry["kind"] != "application" || entry["value"] != "src="+source+";mode=quick" {
			t.Fatal("quick-turn context drift")
		}
	}
}

func TestResumeStateCarriesCurrentMainExecutionProfile(t *testing.T) {
	raw := []byte(`{"model":"gpt-current","reasoningEffort":"xhigh","serviceTier":"fast","thread":{"status":{"type":"idle"}}}`)
	idle, profile, err := resumedThreadState(rpcMessage{Result: raw})
	if err != nil || !idle {
		t.Fatalf("resume state rejected: idle=%v err=%v", idle, err)
	}
	params := map[string]any{}
	applyExecutionProfile(params, profile)
	if params["model"] != "gpt-current" || params["effort"] != "xhigh" ||
		params["serviceTier"] != "fast" {
		t.Fatal("effective execution profile was not propagated")
	}
}

func TestTurnCancellationInterruptsEveryCanonicalWaitWithoutCancelingClientLifetime(t *testing.T) {
	for _, tc := range []struct {
		name      string
		phase     string
		uncertain bool
	}{
		{name: "initialize", phase: "initialize"},
		{name: "resume", phase: "resume"},
		{name: "turn-start-response", phase: "start", uncertain: true},
		{name: "active-turn", phase: "active", uncertain: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			home, err := os.MkdirTemp("/tmp", "router-codex-cancel-")
			if err != nil {
				t.Fatal(err)
			}
			defer os.RemoveAll(home)
			socket := filepath.Join(home, "app-server-control", "app-server-control.sock")
			if err := os.MkdirAll(filepath.Dir(socket), 0700); err != nil {
				t.Fatal(err)
			}
			listener, err := net.Listen("unix", socket)
			if err != nil {
				t.Fatal(err)
			}
			defer listener.Close()
			reached := make(chan struct{})
			var reachedOnce sync.Once
			var turnStarts atomic.Int32
			server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				conn, err := (&websocket.Upgrader{}).Upgrade(w, r, nil)
				if err != nil {
					return
				}
				defer conn.Close()
				signalPhase := func(phase string) bool {
					if tc.phase != phase {
						return false
					}
					reachedOnce.Do(func() { close(reached) })
					var ignored map[string]any
					_ = conn.ReadJSON(&ignored)
					return true
				}
				var request map[string]any
				if conn.ReadJSON(&request) != nil || signalPhase("initialize") {
					return
				}
				_ = conn.WriteJSON(map[string]any{"id": 0, "result": map[string]any{}})
				if conn.ReadJSON(&request) != nil {
					return
				}
				if conn.ReadJSON(&request) != nil || signalPhase("resume") {
					return
				}
				resumeID := int(request["id"].(float64))
				_ = conn.WriteJSON(map[string]any{"id": resumeID, "result": map[string]any{
					"thread": map[string]any{"status": map[string]any{"type": "idle"}},
				}})
				if conn.ReadJSON(&request) != nil {
					return
				}
				turnStarts.Add(1)
				if signalPhase("start") {
					return
				}
				requestID := int(request["id"].(float64))
				_ = conn.WriteJSON(map[string]any{"id": requestID, "result": map[string]any{
					"turn": map[string]any{"id": "fake-turn"},
				}})
				if !signalPhase("active") {
					return
				}
			})}
			go server.Serve(listener)
			defer server.Close()

			cfg := testClientConfig(home, home)
			cfg.ResponseTimeout = time.Minute
			client, err := New(context.Background(), cfg)
			if err != nil {
				t.Fatal(err)
			}
			defer client.Close()
			turnCtx, cancelTurn := context.WithCancel(context.Background())
			done := make(chan error, 1)
			go func() {
				_, _, err := client.Turn(turnCtx, "thread", "job", "feishu", []byte("work"), nil, func(string) error { return nil })
				done <- err
			}()
			select {
			case <-reached:
			case <-time.After(time.Second):
				t.Fatalf("canonical wait phase %s not reached", tc.phase)
			}
			cancelStarted := time.Now()
			cancelTurn()
			select {
			case err := <-done:
				if err == nil {
					t.Fatal("cancelled Turn succeeded")
				}
				var uncertain *model.UncertainError
				if errors.As(err, &uncertain) != tc.uncertain {
					t.Fatalf("phase=%s error=%T uncertain=%v", tc.phase, err, tc.uncertain)
				}
			case <-time.After(250 * time.Millisecond):
				t.Fatalf("phase=%s ignored per-Turn cancellation", tc.phase)
			}
			if elapsed := time.Since(cancelStarted); elapsed >= 250*time.Millisecond {
				t.Fatalf("phase=%s cancellation latency=%s", tc.phase, elapsed)
			}
			if client.ctx.Err() != nil {
				t.Fatalf("phase=%s cancelled independent client lifetime", tc.phase)
			}
			wantStarts := int32(0)
			if tc.phase == "start" || tc.phase == "active" {
				wantStarts = 1
			}
			if turnStarts.Load() != wantStarts {
				t.Fatalf("phase=%s turn starts=%d want=%d", tc.phase, turnStarts.Load(), wantStarts)
			}
		})
	}
}

func TestResumeStatusMustBeIdle(t *testing.T) {
	for _, tc := range []struct {
		name, status string
		idle         bool
		valid        bool
	}{
		{name: "idle", status: "idle", idle: true, valid: true},
		{name: "active", status: "active", valid: true},
		{name: "not-loaded", status: "notLoaded", valid: true},
		{name: "system-error", status: "systemError", valid: true},
		{name: "unknown", status: "future"},
		{name: "missing"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			raw, _ := json.Marshal(map[string]any{
				"thread": map[string]any{"status": map[string]any{"type": tc.status}},
			})
			idle, err := resumedThreadIdle(rpcMessage{Result: raw})
			if (err == nil) != tc.valid || idle != tc.idle {
				t.Fatalf("idle=%v err=%v", idle, err)
			}
		})
	}
}

func TestPermissionContractRejectsEscalation(t *testing.T) {
	root := t.TempDir()
	cfg := testClientConfig(root, root)
	cfg.RuntimeWorkspaceRoots = []string{root}
	client, err := New(context.Background(), cfg)
	if err != nil {
		t.Fatal(err)
	}
	client.Close()
	for _, profile := range []string{
		"persona-networked",
		"owner-maintenance",
		":danger-full-access",
	} {
		expanded := testClientConfig(root, root)
		expanded.PermissionProfile = profile
		if _, err := New(context.Background(), expanded); err == nil {
			t.Fatalf("expanded permission profile %q accepted", profile)
		}
	}
	invalidRoot := testClientConfig(root, root)
	invalidRoot.RuntimeWorkspaceRoots = []string{"relative"}
	if _, err := New(context.Background(), invalidRoot); err == nil {
		t.Fatal("relative runtime root accepted")
	}
	if ValidPermissionContract("persona-standard", "never", "never") {
		t.Fatal("non-interactive main approval accepted")
	}
	if ValidPermissionContract("persona-standard", "on-request", "on-request") {
		t.Fatal("interactive platform approval accepted")
	}
}

func TestStandardRuntimeRootsAreExact(t *testing.T) {
	codexSpace := filepath.Join(t.TempDir(), "CodexSpace")
	workspace := filepath.Join(codexSpace, "Private_Test", "project")
	roots := []string{
		filepath.Join(codexSpace, "Private_Test"),
		filepath.Join(codexSpace, "Public_Inbox"),
		filepath.Join(codexSpace, "Public_Tools"),
	}
	if !ValidStandardRuntimeRoots(workspace, roots) {
		t.Fatal("exact standard roots rejected")
	}
	if ValidStandardRuntimeRoots(workspace, roots[:2]) {
		t.Fatal("missing public root accepted")
	}
	extra := append(append([]string(nil), roots...), filepath.Join(codexSpace, "Public_Other"))
	if ValidStandardRuntimeRoots(workspace, extra) {
		t.Fatal("extra root accepted")
	}
	duplicate := []string{roots[0], roots[1], roots[1]}
	if ValidStandardRuntimeRoots(workspace, duplicate) {
		t.Fatal("duplicate root accepted")
	}
}

func TestLaptopRootsExplicitLayout(t *testing.T) {
	if !ValidDeploymentRoots("laptop-v1", "/tmp/work", []string{"/tmp/work"}) {
		t.Fatal("explicit workspace rejected")
	}
	for _, roots := range [][]string{{"/"}, {"/tmp/work", "/tmp/extra"}, {}} {
		if ValidDeploymentRoots("laptop-v1", "/tmp/work", roots) {
			t.Fatal("extra roots accepted")
		}
	}
	if ValidDeploymentRoots("unknown", "/tmp/work", []string{"/tmp/work"}) {
		t.Fatal("unknown layout accepted")
	}
}
