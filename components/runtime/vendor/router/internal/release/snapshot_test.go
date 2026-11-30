package release

import (
	"codex-persona-router/internal/singleton"
	"codex-persona-router/internal/store"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"
)

func populateSyntheticState(t *testing.T, f fixture) []byte {
	t.Helper()
	for _, dir := range []string{filepath.Join(f.state, "media"), filepath.Join(f.state, "platform")} {
		if err := os.MkdirAll(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	key := []byte("0123456789abcdef0123456789abcdef")
	st, err := store.Open(filepath.Join(f.state, "router.sqlite3"), "test-beta", key)
	if err != nil {
		t.Fatal(err)
	}
	if err := st.Bootstrap("synthetic-thread",
		[]store.OwnerBinding{{Platform: "fake", Account: "account", Owner: "owner"}},
		[]store.EndpointBinding{{Platform: "fake", Account: "account", Conversation: "conversation"}},
	); err != nil {
		st.Close()
		t.Fatal(err)
	}
	if err := st.Close(); err != nil {
		t.Fatal(err)
	}
	for path, body := range map[string]string{
		filepath.Join(f.state, "media", "image.img"):     "synthetic media",
		filepath.Join(f.state, "platform", "checkpoint"): "synthetic checkpoint",
		filepath.Join(f.state, "router.pid"):             "synthetic transient pid",
	} {
		if err := os.WriteFile(path, []byte(body), 0600); err != nil {
			t.Fatal(err)
		}
	}
	return key
}

func TestOfflineSnapshotCoversDatabaseMediaAndCheckpoint(t *testing.T) {
	f := makeFixture(t)
	createFixtureAuthorization(t, f)
	key := populateSyntheticState(t, f)
	path, err := SnapshotState(f.approval, "before-r1")
	if err != nil {
		t.Fatal(err)
	}
	if err := VerifyStateSnapshot(f.approval, path); err != nil {
		t.Fatal(err)
	}
	cloned, err := store.Open(filepath.Join(path, "router.sqlite3"), "test-beta", key)
	if err != nil {
		t.Fatalf("snapshot database did not reopen: %v", err)
	}
	if _, err := cloned.Counts(); err != nil {
		cloned.Close()
		t.Fatalf("snapshot database integrity query failed: %v", err)
	}
	if err := cloned.Close(); err != nil {
		t.Fatal(err)
	}
	for _, rel := range []string{"router.sqlite3", "media/image.img", "platform/checkpoint"} {
		if _, err := os.Stat(filepath.Join(path, filepath.FromSlash(rel))); err != nil {
			t.Fatalf("missing snapshot component %s", rel)
		}
	}
	if _, err := os.Stat(filepath.Join(path, "router.lock")); !os.IsNotExist(err) {
		t.Fatal("transient singleton lock copied")
	}
	if _, err := os.Stat(filepath.Join(path, "router.pid")); !os.IsNotExist(err) {
		t.Fatal("transient pid copied")
	}
}

func TestSnapshotRequiresStoppedRouterAndCleanSQLite(t *testing.T) {
	t.Run("active lock", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		populateSyntheticState(t, f)
		lock, err := singleton.Acquire(f.state)
		if err != nil {
			t.Fatal(err)
		}
		defer lock.Close()
		if _, err := SnapshotState(f.approval, "blocked"); err == nil {
			t.Fatal("live state snapshotted")
		}
	})
	t.Run("wal checkpoint", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		populateSyntheticState(t, f)
		if err := os.WriteFile(filepath.Join(f.state, "router.sqlite3-wal"), []byte("wal"), 0600); err != nil {
			t.Fatal(err)
		}
		path, err := SnapshotState(f.approval, "checkpointed")
		if err != nil {
			t.Fatalf("offline WAL checkpoint failed: %v", err)
		}
		for _, suffix := range []string{"-wal", "-shm"} {
			if _, err := os.Stat(filepath.Join(path, "router.sqlite3"+suffix)); !os.IsNotExist(err) {
				t.Fatal("transient SQLite sidecar copied into snapshot")
			}
		}
	})
	t.Run("busy checkpoint preserves wal", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		populateSyntheticState(t, f)
		database := filepath.Join(f.state, "router.sqlite3")
		command := exec.Command("/usr/bin/sqlite3", "-batch", database)
		stdin, err := command.StdinPipe()
		if err != nil {
			t.Fatal(err)
		}
		if err := command.Start(); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() {
			_, _ = io.WriteString(stdin, "ROLLBACK;\n")
			_ = stdin.Close()
			_ = command.Wait()
		})
		if _, err := io.WriteString(stdin,
			"PRAGMA journal_mode=WAL;\nBEGIN;\nSELECT count(*) FROM metadata;\n"); err != nil {
			t.Fatal(err)
		}
		time.Sleep(100 * time.Millisecond)
		writer := exec.Command("/usr/bin/sqlite3", "-batch", database,
			"CREATE TABLE IF NOT EXISTS snapshot_busy_guard(value TEXT); INSERT INTO snapshot_busy_guard VALUES('committed');")
		if output, err := writer.CombinedOutput(); err != nil {
			t.Fatalf("test writer failed: %v", string(output))
		}
		wal := filepath.Join(f.state, "router.sqlite3-wal")
		deadline := time.Now().Add(2 * time.Second)
		for {
			if info, err := os.Stat(wal); err == nil && info.Size() > 0 {
				break
			}
			if time.Now().After(deadline) {
				t.Fatal("test writer did not create WAL")
			}
			time.Sleep(10 * time.Millisecond)
		}
		if _, err := SnapshotState(f.approval, "busy"); err == nil {
			t.Fatal("busy checkpoint was snapshotted")
		}
		if info, err := os.Stat(wal); err != nil || info.Size() == 0 {
			t.Fatal("failed snapshot removed live WAL")
		}
	})
}

func TestSnapshotRejectsSymlinkAndDetectsTamper(t *testing.T) {
	t.Run("source symlink", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		populateSyntheticState(t, f)
		if err := os.Symlink(filepath.Join(f.state, "router.sqlite3"), filepath.Join(f.state, "alias")); err != nil {
			t.Fatal(err)
		}
		if _, err := SnapshotState(f.approval, "symlink"); err == nil {
			t.Fatal("state symlink snapshotted")
		}
	})
	t.Run("snapshot tamper", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		populateSyntheticState(t, f)
		path, err := SnapshotState(f.approval, "tamper")
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(path, "router.sqlite3"), []byte("changed"), 0600); err != nil {
			t.Fatal(err)
		}
		if err := VerifyStateSnapshot(f.approval, path); err == nil {
			t.Fatal("tampered snapshot accepted")
		}
	})
	t.Run("snapshot directory mode", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		populateSyntheticState(t, f)
		path, err := SnapshotState(f.approval, "mode")
		if err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(filepath.Join(path, "media"), 0755); err != nil {
			t.Fatal(err)
		}
		if err := VerifyStateSnapshot(f.approval, path); err == nil {
			t.Fatal("broad snapshot directory accepted")
		}
	})
}
