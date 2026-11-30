package maincontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/store"
)

type observedLiveThreads struct {
	*codexapp.Client
	record  func(any)
	created []string
}

func (c *observedLiveThreads) ReadThread(ctx context.Context, id string) (codexapp.ThreadSummary, error) {
	s, err := c.Client.ReadThread(ctx, id)
	message := ""
	if err != nil {
		message = err.Error()
	}
	c.record(map[string]any{"method": "thread/read", "id": id, "summary": s, "error": message})
	return s, err
}

func (c *observedLiveThreads) StartFreshThread(ctx context.Context, project string) (codexapp.ThreadSummary, error) {
	s, err := c.Client.StartFreshThread(ctx, project)
	if s.ID != "" {
		c.created = append(c.created, s.ID)
	}
	message := ""
	if err != nil {
		message = err.Error()
	}
	c.record(map[string]any{"method": "thread/start", "requested_project": project, "summary": s, "error": message})
	return s, err
}

func TestLiveIsolatedOperator(t *testing.T) {
	if os.Getenv("SYSTEM_OPERATOR_PROBE") != "two-ordinary-threads-isolated-store" {
		t.Skip("owner-terminal experiment not requested")
	}
	var cfg codexapp.Config
	if err := json.Unmarshal([]byte(os.Getenv("SYSTEM_PROJECT_PROBE_CONFIG")), &cfg); err != nil {
		t.Fatal(err)
	}
	dir := os.Getenv("SYSTEM_OPERATOR_PROBE_DIR")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	f, err := os.OpenFile(filepath.Join(dir, "trace.jsonl"), os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	enc := json.NewEncoder(f)
	record := func(v any) {
		if err := enc.Encode(v); err != nil {
			t.Fatal(err)
		}
		if err := f.Sync(); err != nil {
			t.Fatal(err)
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Minute)
	defer cancel()
	client, err := codexapp.New(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	c := &observedLiveThreads{Client: client, record: record}
	defer func() {
		cleanupCtx, stop := context.WithTimeout(context.Background(), time.Minute)
		defer stop()
		for _, id := range c.created {
			err := client.DeleteThread(cleanupCtx, id)
			record(map[string]any{"phase": "cleanup", "id": id, "deleted": err == nil})
			if err != nil {
				t.Errorf("cleanup %s: %v", id, err)
			}
		}
	}()
	// The production main is read only to obtain its project; never resume it.
	source, err := client.ReadThread(ctx, "019a0000-0000-7000-8000-000000000001")
	if err != nil {
		t.Fatal(err)
	}
	seed, err := c.StartFreshThread(ctx, source.ProjectID)
	if err != nil {
		t.Fatal(err)
	}
	if err := c.InitializeFreshThread(ctx, seed.ID); err != nil {
		t.Fatal(err)
	}
	st, err := store.Open(filepath.Join(dir, "router.db"), "probe", bytes.Repeat([]byte{7}, 32))
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()
	if err := st.Bootstrap(seed.ID, []store.OwnerBinding{{Platform: "fake", Account: "a", Owner: "o"}}, []store.EndpointBinding{{Platform: "fake", Account: "a", Conversation: "c"}}); err != nil {
		t.Fatal(err)
	}
	observe := os.Getenv("SYSTEM_OBSERVE_PROJECT") == "1"
	observeProject := func(label, id string) {
		started := time.Now()
		for _, at := range []time.Duration{0, 100 * time.Millisecond, 500 * time.Millisecond, 2 * time.Second, 5 * time.Second} {
			if remaining := at - time.Since(started); remaining > 0 {
				time.Sleep(remaining)
			}
			summary, readErr := client.ReadThread(ctx, id)
			message := ""
			if readErr != nil {
				message = readErr.Error()
			}
			record(map[string]any{"phase": label, "elapsed_ms": time.Since(started).Milliseconds(),
				"id": id, "project": summary.ProjectID, "expected_project": source.ProjectID, "error": message})
		}
	}
	op := &Operator{Store: st, Threads: c, Workspace: cfg.Workspace, ProtectedMainTitle: "主会话 - 轮换测试",
		TestHook: func(phase string) error {
			record(map[string]any{"phase": phase})
			if observe && phase == "created" {
				observeProject("project_before_initialization", c.created[len(c.created)-1])
			}
			return nil
		}}
	result, rotateErr := op.Rotate(ctx, "isolated-probe")
	r, recordErr := st.Rotation("isolated-probe")
	message := ""
	if rotateErr != nil {
		message = rotateErr.Error()
	}
	record(map[string]any{"phase": "result", "result": result, "error": message, "transaction": r, "transaction_read_ok": recordErr == nil})
	if observe && rotateErr != nil && recordErr == nil && r.Phase == "created" {
		// Only the test candidate is initialized. Never resume this isolated
		// transaction after the manual experiment; cleanup below removes it.
		if err := client.InitializeFreshThread(ctx, r.NewThreadID); err != nil {
			t.Fatal(err)
		}
		observeProject("project_after_initialization", r.NewThreadID)
		record(map[string]any{"phase": "observation_complete", "rotation_committed": false})
		return
	}
	if rotateErr != nil || !result.Committed {
		t.Fatalf("isolated rotation: %+v %v", result, rotateErr)
	}
}
