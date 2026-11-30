// Fixed-main GUI guard; the supervisor recreates it when the binding changes.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"sync"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/gorilla/websocket"
)

func deniedReply(raw []byte, protected string) ([]byte, string) {
	var req struct {
		ID     json.RawMessage `json:"id"`
		Method string          `json:"method"`
		Params struct {
			ThreadID string `json:"threadId"`
		} `json:"params"`
	}
	if json.Unmarshal(raw, &req) != nil || req.Params.ThreadID != protected ||
		(req.Method != "thread/archive" && req.Method != "thread/delete") {
		return nil, ""
	}
	id := req.ID
	if len(id) == 0 {
		id = json.RawMessage("null")
	}
	reply, _ := json.Marshal(map[string]any{"id": id, "error": map[string]any{
		"code": -32001, "message": "Protected main cannot be archived or deleted through this GUI connection. Use the main rotation workflow.",
		"data": map[string]string{"reason": "protected_main"},
	}})
	return reply, req.Method
}

type proxy struct {
	protected    string
	workspace    string
	permissions  string
	dial         func(context.Context) (*websocket.Conn, error)
	ctx          context.Context
	connections  atomic.Int64
	archives     atomic.Int64
	deletes      atomic.Int64
	upMessages   atomic.Int64
	downMessages atomic.Int64
}

// Main's owner-managed contract takes precedence over GUI's cached cwd and
// legacy sandbox selection. Preserve every unrelated field as raw JSON.
func mainRequest(raw []byte, protected, workspace, permissions string) []byte {
	var req map[string]json.RawMessage
	if json.Unmarshal(raw, &req) != nil {
		return raw
	}
	var method string
	if json.Unmarshal(req["method"], &method) != nil || (method != "thread/resume" && method != "turn/start") {
		return raw
	}
	var params map[string]json.RawMessage
	if json.Unmarshal(req["params"], &params) != nil || params == nil {
		return raw
	}
	var threadID string
	if json.Unmarshal(params["threadId"], &threadID) != nil || threadID != protected {
		return raw
	}
	// Honor the owner's explicit GUI network choice within the two reviewed
	// profiles. Other values keep the configured standard profile.
	var selected string
	if json.Unmarshal(params["permissions"], &selected) == nil &&
		(selected == "persona-standard" || selected == "persona-networked") {
		permissions = selected
	}
	delete(params, "sandbox")
	delete(params, "sandboxPolicy")
	for key, value := range map[string]any{
		"cwd": workspace, "permissions": permissions,
		"runtimeWorkspaceRoots": []string{workspace}, "approvalPolicy": "on-request",
	} {
		params[key], _ = json.Marshal(value)
	}
	if method == "turn/start" {
		// The selected environment has its own cwd. Omitting environments
		// reuses sticky state, even when the top-level cwd was repaired.
		params["environments"], _ = json.Marshal([]map[string]any{{
			"environmentId": "local", "cwd": workspace,
			"runtimeWorkspaceRoots": []string{workspace},
		}})
	}
	req["params"], _ = json.Marshal(params)
	result, _ := json.Marshal(req)
	return result
}

func (p *proxy) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	// GUI uses /rpc; MQElite's existing Unix WebSocket transport uses /.
	// Both paths address the same app-server protocol.
	if r.URL.Path != "/rpc" && r.URL.Path != "/" {
		http.NotFound(w, r)
		return
	}
	up, err := p.dial(r.Context())
	if err != nil {
		http.Error(w, "test backend unavailable", http.StatusBadGateway)
		return
	}
	defer up.Close()
	// The listener is a private Unix socket owned by the test supervisor.
	u := websocket.Upgrader{CheckOrigin: func(*http.Request) bool { return true }}
	down, err := u.Upgrade(w, r, nil)
	if err != nil {
		return
	}
	defer down.Close()
	p.connections.Add(1)
	defer p.connections.Add(-1)
	var writer sync.Mutex
	writeDown := func(kind int, raw []byte) error {
		writer.Lock()
		defer writer.Unlock()
		_ = down.SetWriteDeadline(time.Now().Add(30 * time.Second))
		return down.WriteMessage(kind, raw)
	}
	done := make(chan struct{}, 2)
	go func() {
		defer func() { done <- struct{}{} }()
		for {
			kind, raw, err := down.ReadMessage()
			if err != nil {
				return
			}
			if reply, method := deniedReply(raw, p.protected); reply != nil {
				if method == "thread/archive" {
					p.archives.Add(1)
				} else {
					p.deletes.Add(1)
				}
				if writeDown(websocket.TextMessage, reply) != nil {
					return
				}
				continue
			}
			if kind == websocket.TextMessage {
				raw = mainRequest(raw, p.protected, p.workspace, p.permissions)
			}
			_ = up.SetWriteDeadline(time.Now().Add(30 * time.Second))
			if up.WriteMessage(kind, raw) != nil {
				return
			}
			p.upMessages.Add(1)
		}
	}()
	go func() {
		defer func() { done <- struct{}{} }()
		for {
			kind, raw, err := up.ReadMessage()
			if err != nil {
				return
			}
			if writeDown(kind, raw) != nil {
				return
			}
			p.downMessages.Add(1)
		}
	}()
	select {
	case <-done:
	case <-p.ctx.Done():
	}
	// Closing both legs releases a blocked read/write without replaying turns.
	_ = down.Close()
	_ = up.Close()
}

func main() {
	listen := flag.String("listen", "", "private Unix socket")
	backend := flag.String("backend", "", "existing backend Unix socket")
	mainID := flag.String("main", "", "fixed synthetic main ID")
	workspace := flag.String("workspace", "", "owner-managed main working directory")
	permissions := flag.String("permissions", "", "owner-managed named permission profile")
	report := flag.String("report", "", "content-free statistics JSON")
	flag.Parse()
	if *mainID == "" || *permissions == "" || !filepath.IsAbs(*workspace) || *listen == *backend || !filepath.IsAbs(*listen) || !filepath.IsAbs(*backend) || !filepath.IsAbs(*report) {
		panic("invalid test config")
	}
	info, err := os.Lstat(filepath.Dir(*listen))
	if err != nil || !info.IsDir() || info.Mode().Perm() != 0700 {
		panic("private listener directory required")
	}
	if _, err := os.Lstat(*listen); !os.IsNotExist(err) {
		panic("listener path occupied")
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	dialer := websocket.Dialer{HandshakeTimeout: 10 * time.Second, NetDialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", *backend)
	}}
	p := &proxy{ctx: ctx, protected: *mainID, workspace: *workspace, permissions: *permissions, dial: func(ctx context.Context) (*websocket.Conn, error) {
		c, r, e := dialer.DialContext(ctx, "ws://localhost/rpc", nil)
		if r != nil && r.Body != nil {
			r.Body.Close()
		}
		return c, e
	}}
	var reportMu sync.Mutex
	var lastReport string
	save := func() {
		reportMu.Lock()
		defer reportMu.Unlock()
		data, _ := json.MarshalIndent(map[string]any{"main_id": *mainID, "connections": p.connections.Load(),
			"denied_archive": p.archives.Load(), "denied_delete": p.deletes.Load(),
			"forwarded_to_backend": p.upMessages.Load(), "forwarded_to_gui": p.downMessages.Load()}, "", "  ")
		if string(data) == lastReport {
			return
		}
		if os.WriteFile(*report+".tmp", append(data, '\n'), 0600) == nil {
			if os.Rename(*report+".tmp", *report) == nil {
				lastReport = string(data)
			}
		}
	}
	ln, err := net.Listen("unix", *listen)
	if err != nil {
		panic(err)
	}
	defer ln.Close()
	if err = os.Chmod(*listen, 0600); err != nil {
		panic(err)
	}
	save()
	server := &http.Server{Handler: p, ReadHeaderTimeout: 10 * time.Second}
	go func() { <-ctx.Done(); _ = server.Close() }()
	go func() {
		ticker := time.NewTicker(30 * time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-ticker.C:
				save()
			case <-ctx.Done():
				return
			}
		}
	}()
	fmt.Println("Test GUI proxy listening")
	err = server.Serve(ln)
	save()
	if err != nil && err != http.ErrServerClosed {
		panic(err)
	}
}
