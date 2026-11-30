package store

import (
	"bytes"
	"codex-persona-router/internal/model"
	"errors"
	"testing"
)

func TestIngressKeySeparationAndMigrationTombstone(t *testing.T) {
	s := newStore(t)
	original := s.Digest("history", "epoch")
	oldKey := bytes.Repeat([]byte{7}, 32)
	if err := s.ConfigureIngressKey(oldKey); err != nil {
		t.Fatal(err)
	}
	if s.Digest("history", "epoch") != original {
		t.Fatal("main key changed")
	}
	event := s.EventDigest("feishu", "acct", "message-1")
	if event == s.Digest("feishu", "acct", "message-1") {
		t.Fatal("event key not separated")
	}
	// A migrated tombstone has no local job and must still suppress redelivery.
	if err := s.execParams("INSERT INTO inbound_events VALUES(?,?,'queued',?)", event, "feishu", int64(1)); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Enqueue("feishu", "acct", "message-1", "main", []byte("p"), nil); !errors.Is(err, model.ErrDuplicate) {
		t.Fatalf("got %v", err)
	}
	if err := s.ConfigureIngressKey(bytes.Repeat([]byte{8}, 32)); err == nil {
		t.Fatal("wrong key accepted")
	}
	if err := s.ConfigureIngressKey(oldKey); err != nil {
		t.Fatal(err)
	}
	path := s.path
	if err := s.Close(); err != nil {
		t.Fatal(err)
	}
	reopened, err := Open(path, "test-beta", make([]byte, 32))
	if err != nil {
		t.Fatal(err)
	}
	defer reopened.Close()
	if _, err := reopened.Enqueue("feishu", "acct", "message-unconfigured", "main", []byte("p"), nil); err == nil {
		t.Fatal("unconfigured library caller accepted ingress")
	}
	if err := reopened.ConfigureIngressKey(make([]byte, 32)); err == nil {
		t.Fatal("missing explicit ingress configuration accepted")
	}
	if err := reopened.ConfigureIngressKey(oldKey); err != nil {
		t.Fatal(err)
	}
	if reopened.Digest("history", "epoch") != original {
		t.Fatal("history changed after reopen")
	}
	if _, err := reopened.Enqueue("feishu", "acct", "message-1", "main", []byte("p"), nil); !errors.Is(err, model.ErrDuplicate) {
		t.Fatalf("reopen duplicate: %v", err)
	}
	if _, err := reopened.Enqueue("feishu", "acct", "message-2", "main", []byte("p"), nil); err != nil {
		t.Fatal(err)
	}
}
