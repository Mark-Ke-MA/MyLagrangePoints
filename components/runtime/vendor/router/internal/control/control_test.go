package control

import (
	"codex-persona-router/internal/model"
	"codex-persona-router/internal/securefs"
	"codex-persona-router/internal/store"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func testState(t *testing.T) *store.Store {
	d := filepath.Join(t.TempDir(), "state")
	os.Mkdir(d, 0700)
	s, err := store.Open(filepath.Join(d, "router.db"), "p", make([]byte, 32))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { s.Close() })
	return s
}
func TestProtectedBootstrapIdempotentAndMainImmutable(t *testing.T) {
	s := testState(t)
	root := filepath.Join(t.TempDir(), "protected")
	os.Mkdir(root, 0700)
	thread := filepath.Join(root, "thread")
	bindings := filepath.Join(root, "bindings")
	securefs.AtomicPrivateWrite(thread, []byte("existing-main"))
	raw, _ := json.Marshal(Bindings{Owners: []store.OwnerBinding{{Platform: "fake", Account: "a", Owner: "owner"}}, Endpoints: []store.EndpointBinding{{Platform: "fake", Account: "a", Conversation: "c"}}})
	securefs.AtomicPrivateWrite(bindings, raw)
	if err := BootstrapFromProtectedFiles(s, thread, bindings); err != nil {
		t.Fatal(err)
	}
	if err := BootstrapFromProtectedFiles(s, thread, bindings); err != nil {
		t.Fatal(err)
	}
	ok, err := s.OwnerAuthorized("fake", "a", "owner")
	if err != nil || !ok {
		t.Fatal("owner not imported")
	}
	securefs.AtomicPrivateWrite(thread, []byte("replacement"))
	if err := BootstrapFromProtectedFiles(s, thread, bindings); !errors.Is(err, model.ErrProtectedAlias) {
		t.Fatalf("main replaced: %v", err)
	}
}

func TestProtectedBindingsRejectUnknownOrTrailingData(t *testing.T) {
	root := filepath.Join(t.TempDir(), "protected")
	if err := os.Mkdir(root, 0700); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(root, "bindings")
	for _, raw := range [][]byte{
		[]byte(`{"owners":[],"endpoints":[],"unexpected":true}`),
		[]byte(`{"owners":[],"endpoints":[]} {}`),
	} {
		if err := securefs.AtomicPrivateWrite(path, raw); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadBindingsFromProtectedFile(path); err == nil {
			t.Fatal("non-strict binding data accepted")
		}
	}
}

func TestReconciliationRequiresEvidenceAndDisposition(t *testing.T) {
	s := testState(t)
	s.Bootstrap("main", nil, []store.EndpointBinding{{Platform: "fake", Account: "a", Conversation: "c"}})
	j, err := s.Enqueue("fake", "a", "event", "main", []byte("x"), []byte("target"))
	if err != nil {
		t.Fatal(err)
	}
	a, _ := s.Acquire("w", time.Minute)
	s.Transition(a.ID, []model.State{model.Leased}, model.Submitted, "", nil)
	s.Recover()
	if err := Reconcile(s, j.ID, "short", "retry_pre_submit"); err == nil {
		t.Fatal("short evidence accepted")
	}
	if err := Reconcile(s, j.ID, "evidence-token-long", "delivered"); !errors.Is(err, model.ErrUnsafeTransition) {
		t.Fatal("invalid disposition accepted")
	}
	if err := Reconcile(s, j.ID, "evidence-token-long", "retry_pre_submit"); err != nil {
		t.Fatal(err)
	}
	got, _ := s.Job(j.ID)
	if got.State != model.RetryablePreSubmit {
		t.Fatalf("%s", got.State)
	}
}
