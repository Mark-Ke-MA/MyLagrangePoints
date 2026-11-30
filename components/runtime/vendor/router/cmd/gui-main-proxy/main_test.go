package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestOnlyProtectedLifecycleRejected(t *testing.T) {
	for _, method := range []string{"thread/archive", "thread/delete"} {
		raw := []byte(`{"id":9007199254740993,"method":"` + method + `","params":{"threadId":"main"}}`)
		reply, got := deniedReply(raw, "main")
		if got != method || !strings.Contains(string(reply), `9007199254740993`) || !strings.Contains(string(reply), `protected_main`) {
			t.Fatal(string(reply), got)
		}
		if r, _ := deniedReply(raw, "other"); r != nil {
			t.Fatal("ordinary thread blocked")
		}
	}
	for _, raw := range []string{`{"id":"x","result":{"threadId":"main"}}`, `{"method":"thread/realtime/start","params":{"threadId":"main"}}`, `{"method":"turn/start","params":{"threadId":"main"}}`} {
		if r, _ := deniedReply([]byte(raw), "main"); r != nil {
			t.Fatal("non-lifecycle blocked")
		}
	}
}

func TestMainRequestRestoresOwnerContract(t *testing.T) {
	for _, method := range []string{"thread/resume", "turn/start"} {
		raw := []byte(`{"id":9007199254740993,"method":"` + method + `","params":{"threadId":"main","cwd":"/old/work","permissions":"custom","sandbox":"workspace-write","sandboxPolicy":{"type":"workspaceWrite"},"runtimeWorkspaceRoots":["/old/work"],"approvalPolicy":"never","input":[{"type":"text","text":"keep me"}],"model":"model-choice"}}`)
		result := mainRequest(raw, "main", "/owner/work", "persona-standard")
		var req struct {
			ID     json.RawMessage            `json:"id"`
			Params map[string]json.RawMessage `json:"params"`
		}
		if err := json.Unmarshal(result, &req); err != nil {
			t.Fatal(err)
		}
		for key, want := range map[string]string{"cwd": `"/owner/work"`, "permissions": `"persona-standard"`, "approvalPolicy": `"on-request"`, "runtimeWorkspaceRoots": `["/owner/work"]`, "model": `"model-choice"`, "input": `[{"type":"text","text":"keep me"}]`} {
			if string(req.Params[key]) != want {
				t.Fatalf("%s: %s", key, req.Params[key])
			}
		}
		if string(req.ID) != "9007199254740993" || req.Params["sandbox"] != nil || req.Params["sandboxPolicy"] != nil {
			t.Fatal(string(result))
		}
		if string(mainRequest(result, "main", "/owner/work", "persona-standard")) != string(result) {
			t.Fatal("contract is not idempotent")
		}
	}
	for _, raw := range []string{
		`{"id":1,"method":"turn/start","params":{"threadId":"other","cwd":"/other"}}`,
		`{"id":1,"method":"thread/read","params":{"threadId":"main"}}`,
		`{"id":1,"result":{"threadId":"main"}}`, `null`, `not json`,
		`{"method":"thread/resume","params":null}`,
	} {
		if string(mainRequest([]byte(raw), "main", "/owner/work", "persona-standard")) != raw {
			t.Fatal("unrelated message changed")
		}
	}
}

func TestBidirectionalForwardingAndLocalDenial(t *testing.T) {
	for _, path := range []string{"/", "/rpc"} {
		t.Run(path, func(t *testing.T) { checkBidirectionalForwardingAndLocalDenial(t, path) })
	}
}

func TestMainTurnReplacesStickyEnvironment(t *testing.T) {
	for _, selection := range []string{"", `,"environments":null`, `,"environments":[]`, `,"environments":[{"environmentId":"local","cwd":"/old/work","runtimeWorkspaceRoots":["/old/work","/owner/work"]}]`} {
		raw := []byte(`{"id":1,"method":"turn/start","params":{"threadId":"main","cwd":"/owner/work"` + selection + `}}`)
		result := mainRequest(raw, "main", "/owner/work", "persona-standard")
		var request struct {
			Params struct {
				Environments []struct {
					ID    string   `json:"environmentId"`
					Cwd   string   `json:"cwd"`
					Roots []string `json:"runtimeWorkspaceRoots"`
				} `json:"environments"`
			} `json:"params"`
		}
		if err := json.Unmarshal(result, &request); err != nil {
			t.Fatal(err)
		}
		envs := request.Params.Environments
		if len(envs) != 1 || envs[0].ID != "local" || envs[0].Cwd != "/owner/work" || len(envs[0].Roots) != 1 || envs[0].Roots[0] != "/owner/work" {
			t.Fatalf("sticky environment not replaced: %s", result)
		}
		ordinary := strings.Replace(string(raw), `"threadId":"main"`, `"threadId":"other"`, 1)
		if string(mainRequest([]byte(ordinary), "main", "/owner/work", "persona-standard")) != ordinary {
			t.Fatal("ordinary thread environment changed")
		}
	}
	resumed := mainRequest([]byte(`{"id":1,"method":"thread/resume","params":{"threadId":"main"}}`), "main", "/owner/work", "persona-standard")
	if strings.Contains(string(resumed), `"environments"`) {
		t.Fatal("resume does not accept environments")
	}
}

func TestMainHonorsExplicitReviewedNetworkChoice(t *testing.T) {
	for _, method := range []string{"thread/resume", "turn/start"} {
		raw := []byte(`{"id":1,"method":"` + method + `","params":{"threadId":"main","permissions":"persona-networked","cwd":"/old"}}`)
		result := mainRequest(raw, "main", "/owner/work", "persona-standard")
		var req struct {
			Params map[string]json.RawMessage `json:"params"`
		}
		if err := json.Unmarshal(result, &req); err != nil {
			t.Fatal(err)
		}
		if string(req.Params["permissions"]) != `"persona-networked"` || string(req.Params["cwd"]) != `"/owner/work"` || string(req.Params["approvalPolicy"]) != `"on-request"` {
			t.Fatal(string(result))
		}
	}
}

func checkBidirectionalForwardingAndLocalDenial(t *testing.T, path string) {
	u := websocket.Upgrader{}
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		c, err := u.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer c.Close()
		_ = c.WriteMessage(websocket.TextMessage, []byte(`{"id":"tool-1","method":"item/tool/call","params":{"x":1}}`))
		for {
			kind, raw, err := c.ReadMessage()
			if err != nil {
				return
			}
			if c.WriteMessage(kind, raw) != nil {
				return
			}
		}
	}))
	defer upstream.Close()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	p := &proxy{ctx: ctx, protected: "main", workspace: "/owner/work", permissions: "persona-standard", dial: func(ctx context.Context) (*websocket.Conn, error) {
		c, _, e := websocket.DefaultDialer.DialContext(ctx, "ws"+strings.TrimPrefix(upstream.URL, "http"), nil)
		return c, e
	}}
	server := httptest.NewServer(p)
	defer server.Close()
	c, _, err := websocket.DefaultDialer.Dial("ws"+strings.TrimPrefix(server.URL, "http")+path, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	_ = c.SetReadDeadline(time.Now().Add(5 * time.Second))
	_, raw, err := c.ReadMessage()
	if err != nil || !strings.Contains(string(raw), "tool-1") {
		t.Fatal("server initiated request lost", err)
	}
	for _, item := range []struct {
		kind int
		raw  string
	}{{websocket.TextMessage, `{ "id":"tool-1", "result":{"ok":true} }`}, {websocket.BinaryMessage, "synthetic-audio-bytes"}, {websocket.TextMessage, `{"id":2,"method":"thread/archive","params":{"threadId":"ordinary"}}`}} {
		if err = c.WriteMessage(item.kind, []byte(item.raw)); err != nil {
			t.Fatal(err)
		}
		kind, raw, err := c.ReadMessage()
		if err != nil || kind != item.kind || string(raw) != item.raw {
			t.Fatal("message changed", err)
		}
	}
	until := time.Now().Add(time.Second)
	for p.upMessages.Load() != 3 && time.Now().Before(until) {
		time.Sleep(time.Millisecond)
	}
	before := p.upMessages.Load()
	if before != 3 {
		t.Fatal("forwarded message count mismatch")
	}
	_ = c.WriteMessage(websocket.TextMessage, []byte(`{"id":"blocked","method":"thread/delete","params":{"threadId":"main"}}`))
	_, raw, err = c.ReadMessage()
	var response map[string]json.RawMessage
	if err != nil || json.Unmarshal(raw, &response) != nil || response["error"] == nil {
		t.Fatal("missing denial", err)
	}
	if p.deletes.Load() != 1 || p.upMessages.Load() != before {
		t.Fatal("blocked request forwarded")
	}
	request := []byte(`{"id":3,"method":"turn/start","params":{"threadId":"main","cwd":"/old","sandboxPolicy":{"type":"workspaceWrite"}}}`)
	if err := c.WriteMessage(websocket.TextMessage, request); err != nil {
		t.Fatal(err)
	}
	_, raw, err = c.ReadMessage()
	if err != nil || string(raw) != string(mainRequest(request, "main", "/owner/work", "persona-standard")) {
		t.Fatal("upstream did not receive owner contract", err, string(raw))
	}
}
