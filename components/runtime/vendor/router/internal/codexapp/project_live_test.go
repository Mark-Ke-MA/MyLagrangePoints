package codexapp

import (
	"context"
	"encoding/json"
	"os"
	"testing"
	"time"
)

// Explicit owner-terminal probe: creates one ordinary thread using the same
// client methods as rotation. It never opens the Router store or runs Operator.
func TestLiveProjectAssociation(t *testing.T) {
	if os.Getenv("SYSTEM_PROJECT_PROBE") != "create-one-ordinary-thread" {
		t.Skip("owner-terminal project probe not requested")
	}
	var cfg Config
	if err := json.Unmarshal([]byte(os.Getenv("SYSTEM_PROJECT_PROBE_CONFIG")), &cfg); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	c, err := New(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	mainID := os.Getenv("SYSTEM_PROJECT_PROBE_MAIN")
	previous, err := c.ReadThread(ctx, mainID)
	if err != nil {
		t.Fatal(err)
	}
	if previous.ProjectID == "" || previous.Cwd != cfg.Workspace {
		t.Fatal("main must already belong to the intended project and workspace")
	}
	report, err := os.OpenFile(os.Getenv("SYSTEM_PROJECT_PROBE_REPORT"), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		t.Fatal("probe already attempted or report unavailable: ", err)
	}
	defer report.Close()
	enc := json.NewEncoder(report)
	record := func(phase string, thread ThreadSummary) {
		t.Helper()
		if err := enc.Encode(map[string]any{"phase": phase, "source_main": mainID, "project_id": previous.ProjectID, "test_thread": thread}); err != nil {
			t.Fatal(err)
		}
		if err := report.Sync(); err != nil {
			t.Fatal(err)
		}
	}
	record("creating", ThreadSummary{})
	fresh, err := c.StartFreshThread(ctx, previous.ProjectID)
	if err != nil {
		t.Fatal(err)
	}
	record("created", fresh)
	if fresh.ID == mainID || fresh.ProjectID != previous.ProjectID {
		t.Fatal("unexpected created thread or project")
	}
	// Materialize a minimal transcript so the ordinary test thread is visible.
	if err := c.InitializeFreshThread(ctx, fresh.ID); err != nil {
		t.Fatal(err)
	}
	if err := c.SetThreadName(ctx, fresh.ID, "测试 - main 项目继承（非 main）"); err != nil {
		t.Fatal(err)
	}
	fresh, err = c.ReadThread(ctx, fresh.ID)
	if err != nil {
		t.Fatal(err)
	}
	if fresh.ProjectID != previous.ProjectID || fresh.Cwd != cfg.Workspace || fresh.ForkedFromID != "" {
		t.Fatal("persisted test thread contract mismatch")
	}
	after, err := c.ReadThread(ctx, mainID)
	if err != nil {
		t.Fatal(err)
	}
	if after.ID != previous.ID || after.ProjectID != previous.ProjectID || after.Cwd != previous.Cwd {
		t.Fatal("source main metadata changed")
	}
	record("backend_verified_gui_pending", fresh)
}
