package codexapp

import (
	"context"
	"encoding/json"
	"os"
	"testing"
	"time"
)

// Explicit owner-terminal experiment; it never opens the Router database.
func TestLiveFreshReadOrder(t *testing.T) {
	if os.Getenv("SYSTEM_READ_ORDER_PROBE") != "create-and-delete-one-test-thread" {
		t.Skip("owner-terminal experiment not requested")
	}
	var cfg Config
	if err := json.Unmarshal([]byte(os.Getenv("SYSTEM_PROJECT_PROBE_CONFIG")), &cfg); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 4*time.Minute)
	defer cancel()
	c, err := New(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	oldID := "019a0000-0000-7000-8000-000000000001"
	old, err := c.ReadThread(ctx, oldID)
	if err != nil {
		t.Fatal(err)
	}
	report, err := os.OpenFile(os.Getenv("SYSTEM_PROJECT_PROBE_REPORT"), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		t.Fatal(err)
	}
	defer report.Close()
	enc := json.NewEncoder(report)
	record := func(v any) {
		if err := enc.Encode(v); err != nil {
			t.Fatal(err)
		}
		if err := report.Sync(); err != nil {
			t.Fatal(err)
		}
	}
	record(map[string]any{"phase": "before_create"})
	fresh, err := c.StartFreshThread(ctx, old.ProjectID)
	if err != nil {
		t.Fatal(err)
	}
	if fresh.ID == oldID {
		t.Fatal("unexpected test thread identity")
	}
	record(map[string]any{"phase": "created", "thread": fresh})
	defer func() {
		cleanupCtx, stop := context.WithTimeout(context.Background(), 30*time.Second)
		defer stop()
		err := c.DeleteThread(cleanupCtx, fresh.ID)
		record(map[string]any{"phase": "cleanup", "deleted": err == nil, "thread_id": fresh.ID})
		if err != nil {
			t.Errorf("test thread cleanup: %v", err)
		}
	}()
	_, beforeErr := c.ReadThread(ctx, fresh.ID)
	record(map[string]any{"phase": "before_initialization", "read_succeeded": beforeErr == nil})
	if err := c.InitializeFreshThread(ctx, fresh.ID); err != nil {
		t.Fatal(err)
	}
	after, err := c.ReadThread(ctx, fresh.ID)
	if err != nil {
		t.Fatal(err)
	}
	unchanged, err := c.ReadThread(ctx, oldID)
	if err != nil {
		t.Fatal(err)
	}
	if after.ProjectID != old.ProjectID || after.Cwd != old.Cwd || unchanged.ProjectID != old.ProjectID || unchanged.Cwd != old.Cwd {
		t.Fatal("metadata mismatch")
	}
	record(map[string]any{"phase": "verified", "before_read_failed": beforeErr != nil, "after": after, "source_metadata_unchanged": true})
	if beforeErr == nil {
		t.Fatal("hypothesis not reproduced: fresh thread was readable before initialization")
	}
}
