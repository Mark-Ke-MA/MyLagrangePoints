package health

import (
	"bufio"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"testing"
)

func TestUnixOnlyContentFreeStatus(t *testing.T) {
	root, err := os.MkdirTemp("/tmp", "router-health-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(root)
	if err := os.Chmod(root, 0700); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(root, "health.sock")
	s := New(path, func() (map[string]int64, error) { return map[string]int64{"queued": 2}, nil })
	if err := s.Start(); err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	s.SetReady(true)
	c, err := net.Dial("unix", path)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := c.Write([]byte("status\n")); err != nil {
		t.Fatal(err)
	}
	var reply map[string]any
	if err := json.NewDecoder(bufio.NewReader(c)).Decode(&reply); err != nil {
		t.Fatal(err)
	}
	c.Close()
	if reply["ok"] != true || reply["ready"] != true {
		t.Fatalf("%v", reply)
	}
	if len(reply) != 3 {
		t.Fatal("unexpected fields could leak identifiers")
	}
}

func TestStaleSocketRecoveredButSymlinkAndRegularFilePreserved(t *testing.T) {
	root, err := os.MkdirTemp("/tmp", "router-health-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(root)
	path := filepath.Join(root, "health.sock")
	listener, err := net.Listen("unix", path)
	if err != nil {
		t.Fatal(err)
	}
	listener.(*net.UnixListener).SetUnlinkOnClose(false)
	listener.Close()
	server := New(path, func() (map[string]int64, error) { return nil, nil })
	if err := server.Start(); err != nil {
		t.Fatal("stale socket not recovered")
	}
	server.Close()
	target := filepath.Join(root, "target")
	if err := os.WriteFile(target, []byte("keep"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, path); err != nil {
		t.Fatal(err)
	}
	if err := server.Start(); err == nil {
		t.Fatal("symlink health path accepted")
	}
	if _, err := os.Lstat(path); err != nil {
		t.Fatal("symlink was removed")
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte("keep"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := server.Start(); err == nil {
		t.Fatal("regular health path accepted")
	}
	if raw, err := os.ReadFile(path); err != nil || string(raw) != "keep" {
		t.Fatal("regular health file was changed")
	}
}
