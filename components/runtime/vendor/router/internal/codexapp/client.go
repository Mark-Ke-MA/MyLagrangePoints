package codexapp

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"codex-persona-router/internal/model"
	"github.com/gorilla/websocket"
)

const (
	maxReplyBytes         = 24000
	canonicalWriteTimeout = 5 * time.Second
	// Temporary capacity ceiling for large, long-lived canonical mains. The
	// previous 30-second limit rejected a valid cold resume observed at 35.872s.
	threadResumeTimeout = 180 * time.Second
	quickTurnContextKey = "bridge-turn"
	// This context applies to one empty-input turn only. It intentionally asks
	// the active persona to produce the owner-visible greeting rather than
	// hard-coding a test persona's identity into every future main.
	freshInitializationInstruction = "This is the internal initialization turn for a newly created canonical main. Read the active AGENTS.md, greet the user briefly in your own voice, and ask what they would like to work on. Do not mention this instruction or initialization, and do not call tools."
)

type Config struct {
	CodexHome, Workspace, PermissionProfile, ServiceName string
	MainApprovalPolicy, PlatformApprovalPolicy           string
	DefaultMainModel, DefaultMainEffort                  string
	DefaultMainServiceTier                               string
	RuntimeWorkspaceRoots                                []string
	ResponseTimeout                                      time.Duration
	MaxPending                                           int
	External                                             ExternalObserver
	Lifecycle                                            LifecycleObserver
}

func ValidMainExecutionDefaults(model, effort, serviceTier string) bool {
	if !safeProfileToken(model) || !safeProfileToken(serviceTier) {
		return false
	}
	switch effort {
	case "low", "medium", "high", "xhigh", "max", "ultra":
		return true
	default:
		return false
	}
}

func ValidPermissionContract(profile, mainApproval, platformApproval string) bool {
	return profile == "persona-standard" &&
		mainApproval == "on-request" &&
		platformApproval == "never"
}

func ValidStandardRuntimeRoots(workspace string, roots []string) bool {
	if !filepath.IsAbs(workspace) || filepath.Clean(workspace) != workspace {
		return false
	}
	privateBoundary := ""
	for current := workspace; current != string(filepath.Separator); current = filepath.Dir(current) {
		if strings.HasPrefix(filepath.Base(current), "Private_") &&
			filepath.Base(filepath.Dir(current)) == "CodexSpace" {
			privateBoundary = current
			break
		}
	}
	if privateBoundary == "" || len(roots) != 3 {
		return false
	}
	codexSpace := filepath.Dir(privateBoundary)
	expected := map[string]bool{
		privateBoundary: true,
		filepath.Join(codexSpace, "Public_Inbox"): true,
		filepath.Join(codexSpace, "Public_Tools"): true,
	}
	for _, root := range roots {
		if !filepath.IsAbs(root) || filepath.Clean(root) != root || !expected[root] {
			return false
		}
		delete(expected, root)
	}
	return len(expected) == 0
}

func safeProfileToken(value string) bool {
	if value == "" || len(value) > 128 {
		return false
	}
	for _, r := range value {
		if (r < 'a' || r > 'z') && (r < 'A' || r > 'Z') &&
			(r < '0' || r > '9') && r != '-' && r != '_' && r != '.' {
			return false
		}
	}
	return true
}

func configuredMainExecutionProfile(cfg Config) executionProfile {
	return executionProfile{
		Model: cfg.DefaultMainModel, Effort: cfg.DefaultMainEffort,
		ServiceTier: cfg.DefaultMainServiceTier,
	}
}

type ExternalObserver interface {
	Started(threadID, turnID string)
	Completed(threadID, turnID string)
}
type LifecycleObserver interface {
	Connected()
	Archived(threadID string)
	StatusChanged(threadID, status string)
}
type ThreadSummary struct {
	ID, SessionID, ForkedFromID, Cwd, Status, Name, ProjectID string
	Ephemeral                                                 bool
}

type executionProfile struct {
	Model, Effort, ServiceTier string
}

type FreshInitializationState string

const (
	FreshInitializationAbsent     FreshInitializationState = "absent"
	FreshInitializationInProgress FreshInitializationState = "in_progress"
	FreshInitializationComplete   FreshInitializationState = "complete"
	FreshInitializationInvalid    FreshInitializationState = "invalid"
)

type rpcMessage struct {
	ID     json.RawMessage `json:"id,omitempty"`
	Method string          `json:"method,omitempty"`
	Params json.RawMessage `json:"params,omitempty"`
	Result json.RawMessage `json:"result,omitempty"`
	Error  json.RawMessage `json:"error,omitempty"`
}

type connectionState struct {
	conn       *websocket.Conn
	writeJSON  func(any) error
	writeMu    sync.Mutex
	messages   chan rpcMessage
	readErr    chan error
	pending    []rpcMessage
	generation uint64
}
type Client struct {
	cfg           Config
	ctx           context.Context
	cancel        context.CancelFunc
	mu            sync.Mutex
	transportMu   sync.Mutex
	transport     *connectionState
	generation    uint64
	nextID        int
	trackMu       sync.Mutex
	awaitingStart bool
	activeTurnID  string
	preStarted    map[string]string
}

func New(parent context.Context, cfg Config) (*Client, error) {
	if cfg.CodexHome == "" || cfg.Workspace == "" {
		return nil, fmt.Errorf("incomplete canonical daemon configuration")
	}
	if !filepath.IsAbs(cfg.CodexHome) || !filepath.IsAbs(cfg.Workspace) {
		return nil, fmt.Errorf("canonical paths must be absolute")
	}
	if !ValidPermissionContract(cfg.PermissionProfile, cfg.MainApprovalPolicy, cfg.PlatformApprovalPolicy) {
		return nil, fmt.Errorf("unsupported permission contract")
	}
	if len(cfg.RuntimeWorkspaceRoots) == 0 {
		cfg.RuntimeWorkspaceRoots = []string{cfg.Workspace}
	}
	for _, root := range cfg.RuntimeWorkspaceRoots {
		if !filepath.IsAbs(root) || filepath.Clean(root) != root {
			return nil, fmt.Errorf("invalid runtime workspace root")
		}
	}
	if cfg.ServiceName == "" {
		cfg.ServiceName = "codex_persona_router"
	}
	if cfg.ResponseTimeout == 0 {
		cfg.ResponseTimeout = 4 * time.Minute
	}
	if cfg.MaxPending == 0 {
		cfg.MaxPending = 256
	}
	if cfg.MaxPending < 1 || cfg.MaxPending > 4096 {
		return nil, fmt.Errorf("invalid pending buffer limit")
	}
	ctx, cancel := context.WithCancel(parent)
	return &Client{cfg: cfg, ctx: ctx, cancel: cancel, nextID: 1, preStarted: map[string]string{}}, nil
}
func (c *Client) socketPath() string {
	return filepath.Join(c.cfg.CodexHome, "app-server-control", "app-server-control.sock")
}
func (c *Client) Probe(ctx context.Context) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.connectContext(ctx)
}
func (c *Client) connect() error { return c.connectContext(context.Background()) }
func (c *Client) connectContext(callCtx context.Context) error {
	if err := callCtx.Err(); err != nil {
		return err
	}
	c.transportMu.Lock()
	if c.transport != nil {
		c.transportMu.Unlock()
		return nil
	}
	c.transportMu.Unlock()
	endpoint, err := resolveSocketEndpoint(c.socketPath())
	if err != nil {
		return errors.New("canonical daemon unavailable")
	}
	d := websocket.Dialer{HandshakeTimeout: 10 * time.Second, NetDialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		var nd net.Dialer
		return nd.DialContext(ctx, "unix", endpoint)
	}}
	dialCtx, cancelDial := context.WithCancel(c.ctx)
	stopDial := context.AfterFunc(callCtx, cancelDial)
	conn, response, err := d.DialContext(dialCtx, "ws://codex-app-server/rpc", nil)
	stopDial()
	cancelDial()
	if response != nil && response.Body != nil {
		_ = response.Body.Close()
	}
	if err != nil {
		return errors.New("canonical daemon unavailable")
	}
	c.transportMu.Lock()
	c.generation++
	state := &connectionState{
		conn: conn, writeJSON: conn.WriteJSON,
		messages: make(chan rpcMessage, c.cfg.MaxPending), readErr: make(chan error, 1), generation: c.generation,
	}
	c.transport = state
	c.transportMu.Unlock()
	go c.readLoop(state)
	if err := c.write(map[string]any{"method": "initialize", "id": 0, "params": map[string]any{"capabilities": map[string]bool{"experimentalApi": true}, "clientInfo": map[string]string{"name": "codex_persona_router", "title": "Codex persona router", "version": "0.1.0"}}}); err != nil {
		c.invalidate()
		return errors.New("canonical daemon initialization failed")
	}
	if _, err := c.waitIDContext(callCtx, 0, 15*time.Second); err != nil {
		c.invalidate()
		return err
	}
	_ = c.write(map[string]any{"method": "initialized", "params": map[string]any{}})
	if c.cfg.Lifecycle != nil {
		c.cfg.Lifecycle.Connected()
	}
	return nil
}

func (c *Client) readLoop(state *connectionState) {
	for {
		var m rpcMessage
		if err := state.conn.ReadJSON(&m); err != nil {
			select {
			case state.readErr <- errors.New("canonical daemon disconnected"):
			default:
			}
			return
		}
		c.transportMu.Lock()
		if c.transport != state || c.generation != state.generation {
			c.transportMu.Unlock()
			return
		}
		c.transportMu.Unlock()
		handled, err := c.handleServerRequest(state, m)
		if err != nil {
			select {
			case state.readErr <- err:
			default:
			}
			c.invalidateState(state)
			return
		}
		if handled {
			continue
		}
		queue := c.classifyNotification(m)
		if !queue {
			continue
		}
		select {
		case state.messages <- m:
		default:
			select {
			case state.readErr <- errors.New("canonical daemon event buffer overflow"):
			default:
			}
			return
		case <-c.ctx.Done():
			return
		}
	}
}

func serverRequest(m rpcMessage) bool {
	return m.Method != "" && len(m.ID) != 0
}

func fileChangeDeclineResponse(m rpcMessage) (map[string]any, error) {
	if m.Method != "item/fileChange/requestApproval" || len(m.ID) == 0 {
		return nil, errors.New("file-change approval request rejected")
	}
	if !json.Valid(m.ID) {
		return nil, errors.New("file-change approval id rejected")
	}
	decoder := json.NewDecoder(strings.NewReader(string(m.ID)))
	decoder.UseNumber()
	var id any
	if decoder.Decode(&id) != nil {
		return nil, errors.New("file-change approval id rejected")
	}
	switch id.(type) {
	case string, json.Number:
	default:
		return nil, errors.New("file-change approval id rejected")
	}
	var params struct {
		ThreadID string `json:"threadId"`
		TurnID   string `json:"turnId"`
		ItemID   string `json:"itemId"`
	}
	if json.Unmarshal(m.Params, &params) != nil || params.ThreadID == "" || params.TurnID == "" || params.ItemID == "" {
		return nil, errors.New("file-change approval correlation rejected")
	}
	return map[string]any{
		"id": m.ID,
		"result": map[string]string{
			"decision": "decline",
		},
	}, nil
}

func (c *Client) handleServerRequest(state *connectionState, m rpcMessage) (bool, error) {
	if !serverRequest(m) {
		return false, nil
	}
	if m.Method != "item/fileChange/requestApproval" {
		// Laptop remains the reviewer for command and permission requests.
		return true, nil
	}
	response, err := fileChangeDeclineResponse(m)
	if err != nil {
		return true, err
	}
	if err := c.writeState(state, response); err != nil {
		return true, errors.New("file-change approval decline failed")
	}
	return true, nil
}
func notificationCorrelation(m rpcMessage) (threadID, turnID string, ok bool) {
	if m.Method != "turn/started" && m.Method != "turn/completed" && m.Method != "item/completed" {
		return "", "", false
	}
	var p struct {
		ThreadID string `json:"threadId"`
		TurnID   string `json:"turnId"`
		Turn     struct {
			ID string `json:"id"`
		} `json:"turn"`
	}
	if json.Unmarshal(m.Params, &p) != nil || p.ThreadID == "" {
		return "", "", false
	}
	if p.TurnID == "" {
		p.TurnID = p.Turn.ID
	}
	return p.ThreadID, p.TurnID, p.TurnID != ""
}
func (c *Client) classifyNotification(m rpcMessage) bool {
	if _, ok := responseID(m); ok {
		return true
	}
	if m.Method == "thread/archived" || m.Method == "thread/status/changed" {
		var p struct {
			ThreadID string `json:"threadId"`
			Status   struct {
				Type string `json:"type"`
			} `json:"status"`
		}
		if json.Unmarshal(m.Params, &p) == nil && p.ThreadID != "" && c.cfg.Lifecycle != nil {
			if m.Method == "thread/archived" {
				c.cfg.Lifecycle.Archived(p.ThreadID)
			} else if p.Status.Type != "" {
				c.cfg.Lifecycle.StatusChanged(p.ThreadID, p.Status.Type)
			}
		}
		return false
	}
	threadID, turnID, correlated := notificationCorrelation(m)
	if !correlated {
		return false
	}
	c.trackMu.Lock()
	awaiting, active := c.awaitingStart, c.activeTurnID
	if awaiting && m.Method == "turn/started" {
		c.preStarted[turnID] = threadID
	}
	c.trackMu.Unlock()
	if active != "" && active == turnID {
		return true
	}
	if c.cfg.External != nil {
		if m.Method == "turn/started" {
			c.cfg.External.Started(threadID, turnID)
		} else if m.Method == "turn/completed" {
			c.cfg.External.Completed(threadID, turnID)
		}
	}
	return awaiting
}

func (c *Client) callLocked(ctx context.Context, method string, params any, timeout time.Duration) (rpcMessage, error) {
	if err := c.connectContext(ctx); err != nil {
		return rpcMessage{}, err
	}
	id := c.nextID
	c.nextID++
	if err := c.write(map[string]any{"method": method, "id": id, "params": params}); err != nil {
		return rpcMessage{}, err
	}
	return c.waitIDContext(ctx, id, timeout)
}

func parseThreadSummary(raw json.RawMessage) (ThreadSummary, error) {
	var result struct {
		Thread struct {
			ID, SessionID, ForkedFromID, Cwd, Name, ProjectID string
			Ephemeral                                         bool
			Status                                            struct {
				Type string `json:"type"`
			} `json:"status"`
		} `json:"thread"`
	}
	if json.Unmarshal(raw, &result) != nil || result.Thread.ID == "" {
		return ThreadSummary{}, errors.New("invalid canonical thread response")
	}
	return ThreadSummary{
		ID: result.Thread.ID, SessionID: result.Thread.SessionID,
		ForkedFromID: result.Thread.ForkedFromID, Cwd: result.Thread.Cwd,
		Ephemeral: result.Thread.Ephemeral, Status: result.Thread.Status.Type,
		Name: result.Thread.Name, ProjectID: result.Thread.ProjectID,
	}, nil
}

func (c *Client) ReadThread(ctx context.Context, threadID string) (ThreadSummary, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if threadID == "" {
		return ThreadSummary{}, errors.New("thread read rejected")
	}
	m, err := c.callLocked(ctx, "thread/read", map[string]any{"threadId": threadID, "includeTurns": false}, 30*time.Second)
	if err != nil {
		return ThreadSummary{}, err
	}
	return parseThreadSummary(m.Result)
}

func (c *Client) SetThreadName(ctx context.Context, threadID, name string) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if threadID == "" || name == "" {
		return errors.New("thread naming rejected")
	}
	if _, err := c.callLocked(ctx, "thread/name/set", map[string]any{
		"threadId": threadID, "name": name,
	}, 30*time.Second); err != nil {
		return err
	}
	m, err := c.callLocked(ctx, "thread/read", map[string]any{
		"threadId": threadID, "includeTurns": false,
	}, 30*time.Second)
	if err != nil {
		return err
	}
	summary, err := parseThreadSummary(m.Result)
	if err != nil || summary.ID != threadID || summary.Name != name {
		return errors.New("thread naming verification failed")
	}
	return nil
}

func (c *Client) ArchivedContains(ctx context.Context, threadID string) (bool, error) {
	return c.listContains(ctx, threadID, true)
}

func (c *Client) ActiveContains(ctx context.Context, threadID string) (bool, error) {
	return c.listContains(ctx, threadID, false)
}

func (c *Client) listContains(ctx context.Context, threadID string, archived bool) (bool, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if threadID == "" {
		return false, errors.New("thread list rejected")
	}
	sourceKinds := []string{"cli", "vscode", "exec", "appServer", "subAgent", "subAgentReview", "subAgentCompact", "subAgentThreadSpawn", "subAgentOther", "unknown"}
	var cursor any
	for page := 0; page < 100; page++ {
		params := map[string]any{"archived": archived, "limit": 100, "sourceKinds": sourceKinds}
		if cursor != nil {
			params["cursor"] = cursor
		}
		m, err := c.callLocked(ctx, "thread/list", params, 30*time.Second)
		if err != nil {
			return false, err
		}
		var result struct {
			Data []struct {
				ID string `json:"id"`
			} `json:"data"`
			NextCursor *string `json:"nextCursor"`
		}
		if json.Unmarshal(m.Result, &result) != nil {
			return false, errors.New("invalid canonical thread list")
		}
		for _, item := range result.Data {
			if item.ID == threadID {
				return true, nil
			}
		}
		if result.NextCursor == nil || *result.NextCursor == "" {
			return false, nil
		}
		cursor = *result.NextCursor
	}
	return false, errors.New("canonical thread list limit exceeded")
}

func (c *Client) ResumeThreadIdle(ctx context.Context, threadID string) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	m, err := c.callLocked(ctx, "thread/resume", map[string]any{
		"threadId": threadID, "cwd": c.cfg.Workspace,
		"approvalPolicy":        c.cfg.MainApprovalPolicy,
		"permissions":           c.cfg.PermissionProfile,
		"runtimeWorkspaceRoots": append([]string(nil), c.cfg.RuntimeWorkspaceRoots...),
	}, threadResumeTimeout)
	if err != nil {
		return err
	}
	idle, _, err := resumedThreadState(m)
	if err != nil {
		return err
	}
	if !idle {
		return errors.New("canonical thread is not idle")
	}
	return nil
}

func (c *Client) UnarchiveThread(ctx context.Context, threadID string) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	m, err := c.callLocked(ctx, "thread/unarchive", map[string]any{"threadId": threadID}, 30*time.Second)
	if err != nil {
		return err
	}
	summary, err := parseThreadSummary(m.Result)
	if err != nil || summary.ID != threadID {
		return errors.New("canonical unarchive verification failed")
	}
	return nil
}

func (c *Client) ArchiveThread(ctx context.Context, threadID string) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if threadID == "" {
		return errors.New("thread archive rejected")
	}
	_, err := c.callLocked(ctx, "thread/archive", map[string]any{"threadId": threadID}, 30*time.Second)
	return err
}

func (c *Client) DeleteThread(ctx context.Context, threadID string) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if threadID == "" {
		return errors.New("thread delete rejected")
	}
	_, err := c.callLocked(ctx, "thread/delete", map[string]any{"threadId": threadID}, 30*time.Second)
	return err
}

func (c *Client) StartFreshThread(ctx context.Context, projectID string) (ThreadSummary, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	m, err := c.callLocked(ctx, "thread/start", freshThreadParams(c.cfg, projectID), 30*time.Second)
	if err != nil {
		return ThreadSummary{}, err
	}
	summary, err := parseThreadSummary(m.Result)
	if err != nil {
		return ThreadSummary{}, err
	}
	if err := validateFreshSummary(summary, c.cfg.Workspace); err != nil {
		return ThreadSummary{}, err
	}
	return summary, nil
}

func (c *Client) InitializeFreshThread(ctx context.Context, threadID string) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if threadID == "" {
		return errors.New("fresh initialization rejected")
	}
	if err := c.connectContext(ctx); err != nil {
		return err
	}
	c.trackMu.Lock()
	c.awaitingStart = true
	c.trackMu.Unlock()
	started, err := c.callLocked(ctx, "turn/start", freshInitializationParams(c.cfg, threadID), 30*time.Second)
	if err != nil {
		c.trackMu.Lock()
		c.awaitingStart = false
		c.trackMu.Unlock()
		return err
	}
	turnID, err := startedTurnID(started)
	if err != nil {
		return err
	}
	c.trackMu.Lock()
	c.awaitingStart = false
	c.activeTurnID = turnID
	c.trackMu.Unlock()
	defer func() {
		c.trackMu.Lock()
		c.activeTurnID = ""
		c.trackMu.Unlock()
	}()
	deadline := time.Now().Add(c.cfg.ResponseTimeout)
	if c.cfg.ResponseTimeout <= 0 {
		deadline = time.Now().Add(2 * time.Minute)
	}
	reply := ""
	for time.Now().Before(deadline) {
		m, err := c.nextContext(ctx, time.Until(deadline))
		if err != nil {
			return err
		}
		if text := completedAgentText(m, threadID, turnID); text != "" {
			reply = text
		}
		if text, done := completedTurn(m, threadID, turnID); done {
			if text != "" {
				reply = text
			}
			if !validFreshInitializationReply(reply) {
				return errors.New("fresh initialization verification failed")
			}
			return nil
		}
	}
	return errors.New("fresh initialization timeout")
}

func (c *Client) FreshInitializationState(ctx context.Context, threadID string) (FreshInitializationState, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if threadID == "" {
		return FreshInitializationInvalid, errors.New("fresh initialization read rejected")
	}
	m, err := c.callLocked(ctx, "thread/read", map[string]any{"threadId": threadID, "includeTurns": true}, 30*time.Second)
	if err != nil {
		return FreshInitializationInvalid, err
	}
	return parseFreshInitializationState(m.Result, threadID)
}

func parseFreshInitializationState(raw json.RawMessage, threadID string) (FreshInitializationState, error) {
	var result struct {
		Thread struct {
			ID    string `json:"id"`
			Turns []struct {
				Status string `json:"status"`
				Items  []struct {
					Type string `json:"type"`
					Text string `json:"text"`
				} `json:"items"`
			} `json:"turns"`
		} `json:"thread"`
	}
	if json.Unmarshal(raw, &result) != nil || result.Thread.ID != threadID {
		return FreshInitializationInvalid, errors.New("fresh initialization read rejected")
	}
	if len(result.Thread.Turns) == 0 {
		return FreshInitializationAbsent, nil
	}
	if len(result.Thread.Turns) != 1 {
		return FreshInitializationInvalid, nil
	}
	turn := result.Thread.Turns[0]
	if turn.Status == "inProgress" {
		return FreshInitializationInProgress, nil
	}
	if turn.Status != "completed" {
		return FreshInitializationInvalid, nil
	}
	if len(turn.Items) != 1 || turn.Items[0].Type != "agentMessage" ||
		!validFreshInitializationReply(turn.Items[0].Text) {
		return FreshInitializationInvalid, nil
	}
	return FreshInitializationComplete, nil
}

func validFreshInitializationReply(reply string) bool {
	return utf8.ValidString(reply) && len(reply) > 0 && len(reply) <= maxReplyBytes
}

func freshInitializationParams(cfg Config, threadID string) map[string]any {
	params := map[string]any{
		"threadId": threadID, "input": []any{}, "cwd": cfg.Workspace,
		"approvalPolicy": cfg.MainApprovalPolicy, "permissions": cfg.PermissionProfile,
		"runtimeWorkspaceRoots": append([]string(nil), cfg.RuntimeWorkspaceRoots...),
		"additionalContext": map[string]any{
			"main-initialization": map[string]string{
				"kind": "application", "value": freshInitializationInstruction,
			},
		},
	}
	applyExecutionProfile(params, configuredMainExecutionProfile(cfg))
	return params
}

func validateFreshSummary(summary ThreadSummary, workspace string) error {
	if summary.ID == "" || summary.Ephemeral || summary.ForkedFromID != "" ||
		summary.SessionID == "" || summary.SessionID != summary.ID {
		return errors.New("fresh canonical thread verification failed")
	}
	if summary.Cwd != "" && summary.Cwd != workspace {
		return errors.New("fresh canonical thread workspace mismatch")
	}
	return nil
}

func freshThreadParams(cfg Config, projectID string) map[string]any {
	params := map[string]any{
		"cwd": cfg.Workspace, "approvalPolicy": cfg.MainApprovalPolicy, "permissions": cfg.PermissionProfile,
		"runtimeWorkspaceRoots": append([]string(nil), cfg.RuntimeWorkspaceRoots...),
		"serviceName":           "codex_main_control",
	}
	if projectID != "" {
		params["projectId"] = projectID
	}
	applyExecutionProfile(params, configuredMainExecutionProfile(cfg))
	return params
}

func (c *Client) write(v any) error {
	c.transportMu.Lock()
	state := c.transport
	c.transportMu.Unlock()
	if state == nil {
		return errors.New("not connected")
	}
	return c.writeState(state, v)
}

func (c *Client) writeState(state *connectionState, v any) error {
	state.writeMu.Lock()
	defer state.writeMu.Unlock()
	if state.conn != nil {
		if err := state.conn.SetWriteDeadline(time.Now().Add(canonicalWriteTimeout)); err != nil {
			c.invalidateState(state)
			return errors.New("canonical daemon write deadline failed")
		}
	}
	writer := state.writeJSON
	if writer == nil && state.conn != nil {
		writer = state.conn.WriteJSON
	}
	if writer == nil {
		c.invalidateState(state)
		return errors.New("canonical daemon writer unavailable")
	}
	if err := writer(v); err != nil {
		c.invalidateState(state)
		return errors.New("canonical daemon write failed")
	}
	return nil
}
func (c *Client) next(timeout time.Duration) (rpcMessage, error) {
	return c.nextContext(context.Background(), timeout)
}
func (c *Client) nextContext(callCtx context.Context, timeout time.Duration) (rpcMessage, error) {
	c.transportMu.Lock()
	state := c.transport
	c.transportMu.Unlock()
	if state == nil {
		return rpcMessage{}, errors.New("canonical daemon disconnected")
	}
	if len(state.pending) > 0 {
		m := state.pending[0]
		state.pending = state.pending[1:]
		return m, nil
	}
	select {
	case m := <-state.messages:
		return m, nil
	default:
	}
	timer := time.NewTimer(timeout)
	defer timer.Stop()
	select {
	case m := <-state.messages:
		return m, nil
	case err := <-state.readErr:
		return rpcMessage{}, err
	case <-timer.C:
		return rpcMessage{}, errors.New("canonical daemon timeout")
	case <-callCtx.Done():
		return rpcMessage{}, callCtx.Err()
	case <-c.ctx.Done():
		return rpcMessage{}, c.ctx.Err()
	}
}
func responseID(m rpcMessage) (int, bool) {
	// JSON-RPC identifiers are scoped to one direction. App-server may send a
	// server-initiated request whose numeric id collides with one of this
	// client's outstanding request ids. A response has no method and must carry
	// either result or error; never let a server request satisfy a client wait.
	if m.Method != "" || len(m.ID) == 0 || (len(m.Result) == 0 && len(m.Error) == 0) {
		return 0, false
	}
	var id int
	if json.Unmarshal(m.ID, &id) != nil {
		return 0, false
	}
	return id, true
}
func (c *Client) waitID(id int, timeout time.Duration) (rpcMessage, error) {
	return c.waitIDContext(context.Background(), id, timeout)
}
func (c *Client) waitIDContext(callCtx context.Context, id int, timeout time.Duration) (rpcMessage, error) {
	c.transportMu.Lock()
	state := c.transport
	c.transportMu.Unlock()
	if state == nil {
		return rpcMessage{}, errors.New("canonical daemon disconnected")
	}
	for i, m := range state.pending {
		if got, ok := responseID(m); ok && got == id {
			state.pending = append(state.pending[:i], state.pending[i+1:]...)
			if len(m.Error) > 0 && string(m.Error) != "null" {
				return rpcMessage{}, errors.New("canonical daemon rejected request")
			}
			return m, nil
		}
	}
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		timer := time.NewTimer(time.Until(deadline))
		var m rpcMessage
		var err error
		select {
		case m = <-state.messages:
		default:
			select {
			case m = <-state.messages:
			case err = <-state.readErr:
			case <-timer.C:
				err = errors.New("canonical daemon timeout")
			case <-callCtx.Done():
				err = callCtx.Err()
			case <-c.ctx.Done():
				err = c.ctx.Err()
			}
		}
		timer.Stop()
		if err != nil {
			return rpcMessage{}, err
		}
		if got, ok := responseID(m); ok && got == id {
			if len(m.Error) > 0 && string(m.Error) != "null" {
				return rpcMessage{}, errors.New("canonical daemon rejected request")
			}
			return m, nil
		}
		if len(state.pending) >= c.cfg.MaxPending {
			return rpcMessage{}, errors.New("canonical daemon event buffer overflow")
		}
		state.pending = append(state.pending, m)
	}
	return rpcMessage{}, errors.New("canonical daemon timeout")
}
func (c *Client) Turn(ctx context.Context, threadID, jobID, source string, payload []byte, localImages []string, startedCallback func(string) error) (turnID string, result []byte, err error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	defer func() {
		if err != nil {
			c.invalidate()
		}
	}()
	if threadID == "" || jobID == "" {
		return "", nil, &model.PreSubmitError{Err: errors.New("missing routing correlation")}
	}
	additionalContext, contextErr := quickTurnContext(source)
	if contextErr != nil {
		return "", nil, &model.PreSubmitError{Err: contextErr}
	}
	if err := ctx.Err(); err != nil {
		return "", nil, &model.PreSubmitError{Err: err}
	}
	input, inputErr := turnInput(payload, localImages)
	if inputErr != nil {
		return "", nil, &model.PreSubmitError{Err: inputErr}
	}
	if err := c.connectContext(ctx); err != nil {
		return "", nil, &model.PreSubmitError{Err: err}
	}
	resumeID := c.nextID
	c.nextID++
	if err := ctx.Err(); err != nil {
		return "", nil, &model.PreSubmitError{Err: err}
	}
	if err := c.write(map[string]any{"method": "thread/resume", "id": resumeID, "params": map[string]any{
		"threadId": threadID,
		"cwd":      c.cfg.Workspace,
	}}); err != nil {
		return "", nil, &model.PreSubmitError{Err: err}
	}
	resumed, err := c.waitIDContext(ctx, resumeID, threadResumeTimeout)
	if err != nil {
		return "", nil, &model.PreSubmitError{Err: err}
	}
	idle, profile, err := resumedThreadState(resumed)
	if err != nil {
		return "", nil, &model.PreSubmitError{Err: err}
	}
	if !idle {
		return "", nil, &model.PreSubmitError{Err: errors.New("canonical thread is not idle")}
	}
	requestID := c.nextID
	c.nextID++
	turnParams := map[string]any{
		"threadId": threadID, "input": input, "cwd": c.cfg.Workspace,
		"approvalPolicy": c.cfg.PlatformApprovalPolicy, "permissions": c.cfg.PermissionProfile,
		"runtimeWorkspaceRoots": append([]string(nil), c.cfg.RuntimeWorkspaceRoots...),
		"additionalContext":     additionalContext,
	}
	applyExecutionProfile(turnParams, profile)
	request := map[string]any{"method": "turn/start", "id": requestID, "params": turnParams}
	if err := ctx.Err(); err != nil {
		return "", nil, &model.PreSubmitError{Err: err}
	}
	c.trackMu.Lock()
	c.awaitingStart = true
	c.trackMu.Unlock()
	if err := c.write(request); err != nil {
		c.trackMu.Lock()
		c.awaitingStart = false
		c.trackMu.Unlock()
		return "", nil, &model.UncertainError{Err: err}
	}
	started, err := c.waitIDContext(ctx, requestID, 30*time.Second)
	if err != nil {
		c.trackMu.Lock()
		c.awaitingStart = false
		c.trackMu.Unlock()
		return "", nil, &model.UncertainError{Err: err}
	}
	turnID, err = startedTurnID(started)
	if err != nil {
		c.trackMu.Lock()
		c.awaitingStart = false
		c.trackMu.Unlock()
		return "", nil, &model.UncertainError{Err: err}
	}
	c.trackMu.Lock()
	c.awaitingStart = false
	c.activeTurnID = turnID
	if externalThread, ok := c.preStarted[turnID]; ok {
		if c.cfg.External != nil {
			c.cfg.External.Completed(externalThread, turnID)
		}
	}
	c.preStarted = map[string]string{}
	c.trackMu.Unlock()
	defer func() { c.trackMu.Lock(); c.activeTurnID = ""; c.trackMu.Unlock() }()
	if startedCallback == nil || startedCallback(turnID) != nil {
		return turnID, nil, &model.UncertainError{Err: errors.New("running state persistence failed")}
	}
	deadline := time.Now().Add(c.cfg.ResponseTimeout)
	reply := ""
	for time.Now().Before(deadline) {
		select {
		case <-ctx.Done():
			return turnID, nil, &model.UncertainError{Err: ctx.Err()}
		default:
		}
		m, err := c.nextContext(ctx, time.Until(deadline))
		if err != nil {
			return turnID, nil, &model.UncertainError{Err: err}
		}
		if text := completedAgentText(m, threadID, turnID); text != "" {
			reply = text
		}
		if text, done := completedTurn(m, threadID, turnID); done {
			if text != "" {
				reply = text
			}
			if reply == "" {
				reply = "Codex turn completed without a text reply."
			}
			if err := c.restoreMainApprovalLocked(ctx, threadID); err != nil {
				return turnID, nil, &model.UncertainError{Err: err}
			}
			return turnID, []byte(truncateUTF8(reply, maxReplyBytes)), nil
		}
	}
	return turnID, nil, &model.UncertainError{Err: errors.New("turn timeout")}
}

func (c *Client) restoreMainApprovalLocked(ctx context.Context, threadID string) error {
	_, err := c.callLocked(ctx, "thread/settings/update", map[string]any{
		"threadId": threadID, "approvalPolicy": c.cfg.MainApprovalPolicy,
	}, 30*time.Second)
	if err != nil {
		return errors.New("canonical main approval restoration failed")
	}
	return nil
}

func resumedThreadState(m rpcMessage) (bool, executionProfile, error) {
	var result struct {
		Model           string  `json:"model"`
		ReasoningEffort *string `json:"reasoningEffort"`
		ServiceTier     *string `json:"serviceTier"`
		Thread          struct {
			Status struct {
				Type string `json:"type"`
			} `json:"status"`
		} `json:"thread"`
	}
	if json.Unmarshal(m.Result, &result) != nil || result.Thread.Status.Type == "" {
		return false, executionProfile{}, errors.New("invalid thread resume response")
	}
	profile := executionProfile{Model: result.Model}
	if result.ReasoningEffort != nil {
		profile.Effort = *result.ReasoningEffort
	}
	if result.ServiceTier != nil {
		profile.ServiceTier = *result.ServiceTier
	}
	switch result.Thread.Status.Type {
	case "idle":
		return true, profile, nil
	case "active", "notLoaded", "systemError":
		return false, profile, nil
	default:
		return false, executionProfile{}, errors.New("unknown thread status")
	}
}

func resumedThreadIdle(m rpcMessage) (bool, error) {
	idle, _, err := resumedThreadState(m)
	return idle, err
}

func applyExecutionProfile(params map[string]any, profile executionProfile) {
	if profile.Model != "" {
		params["model"] = profile.Model
	}
	if profile.Effort != "" {
		params["effort"] = profile.Effort
	}
	if profile.ServiceTier != "" {
		params["serviceTier"] = profile.ServiceTier
	}
}

func quickTurnContext(source string) (map[string]any, error) {
	switch source {
	case "feishu", "telegram":
	default:
		return nil, errors.New("unsupported bridge source")
	}
	return map[string]any{
		quickTurnContextKey: map[string]string{
			"kind":  "application",
			"value": "src=" + source + ";mode=quick",
		},
	}, nil
}
func turnInput(payload []byte, localImages []string) ([]map[string]string, error) {
	input := make([]map[string]string, 0, len(localImages)+1)
	if len(payload) > 0 {
		input = append(input, map[string]string{"type": "text", "text": string(payload)})
	}
	for _, path := range localImages {
		if !filepath.IsAbs(path) || filepath.Clean(path) != path {
			return nil, errors.New("unsafe local image path")
		}
		info, err := os.Lstat(path)
		if err != nil || !info.Mode().IsRegular() || info.Mode()&os.ModeSymlink != 0 {
			return nil, errors.New("local image unavailable")
		}
		input = append(input, map[string]string{"type": "localImage", "path": path})
	}
	if len(input) == 0 {
		return nil, errors.New("empty turn input")
	}
	return input, nil
}
func startedTurnID(m rpcMessage) (string, error) {
	var r struct {
		Turn struct {
			ID string `json:"id"`
		} `json:"turn"`
	}
	if json.Unmarshal(m.Result, &r) != nil || r.Turn.ID == "" {
		return "", errors.New("invalid turn response")
	}
	return r.Turn.ID, nil
}
func completedAgentText(m rpcMessage, thread, turn string) string {
	if m.Method != "item/completed" {
		return ""
	}
	var p struct {
		ThreadID, TurnID string
		Item             struct{ Type, Text string }
	}
	if json.Unmarshal(m.Params, &p) != nil || p.ThreadID != thread || p.TurnID != turn || p.Item.Type != "agentMessage" {
		return ""
	}
	return p.Item.Text
}
func completedTurn(m rpcMessage, thread, turn string) (string, bool) {
	if m.Method != "turn/completed" {
		return "", false
	}
	var p struct {
		ThreadID string `json:"threadId"`
		Turn     struct {
			ID    string                        `json:"id"`
			Items []struct{ Type, Text string } `json:"items"`
		} `json:"turn"`
	}
	if json.Unmarshal(m.Params, &p) != nil || p.ThreadID != thread || p.Turn.ID != turn {
		return "", false
	}
	out := ""
	for _, i := range p.Turn.Items {
		if i.Type == "agentMessage" && i.Text != "" {
			out = i.Text
		}
	}
	return out, true
}
func truncateUTF8(s string, n int) string {
	suffix := "\n\n[reply truncated by router]"
	if len(s) <= n {
		return s
	}
	cut := n - len(suffix)
	if cut < 0 {
		cut = 0
	}
	for cut > 0 && !utf8.RuneStart(s[cut]) {
		cut--
	}
	return s[:cut] + suffix
}

func (c *Client) invalidate() {
	c.transportMu.Lock()
	state := c.transport
	c.transport = nil
	c.transportMu.Unlock()
	if state != nil {
		_ = state.conn.Close()
	}
}
func (c *Client) invalidateState(state *connectionState) {
	c.transportMu.Lock()
	if c.transport == state {
		c.transport = nil
	}
	c.transportMu.Unlock()
	if state != nil && state.conn != nil {
		_ = state.conn.Close()
	}
}
func (c *Client) Close() { c.cancel(); c.mu.Lock(); defer c.mu.Unlock(); c.invalidate() }

func ValidDeploymentRoots(layout, workspace string, roots []string) bool {
	if layout == "" {
		return ValidStandardRuntimeRoots(workspace, roots)
	}
	return layout == "laptop-v1" && filepath.IsAbs(workspace) && filepath.Clean(workspace) == workspace && len(roots) == 1 && roots[0] == workspace
}
