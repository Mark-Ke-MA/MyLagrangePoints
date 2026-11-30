package singleton

import (
	"os"
	"path/filepath"
	"testing"
)

func TestProcessLifetimeSingletonAndRelease(t *testing.T) {
	state := filepath.Join(t.TempDir(), "state")
	first, err := Acquire(state)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := Acquire(state); err == nil {
		t.Fatal("second live instance acquired singleton")
	}
	if err := first.Close(); err != nil {
		t.Fatal(err)
	}
	recovered, err := Acquire(state)
	if err != nil {
		t.Fatal("released singleton was not recoverable")
	}
	recovered.Close()
}

func TestSingletonRejectsSymlinkAndBroadFile(t *testing.T) {
	state := filepath.Join(t.TempDir(), "state")
	if err := os.Mkdir(state, 0700); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(state, "target")
	if err := os.WriteFile(target, nil, 0600); err != nil {
		t.Fatal(err)
	}
	lockPath := filepath.Join(state, "router.lock")
	if err := os.Symlink(target, lockPath); err != nil {
		t.Fatal(err)
	}
	if _, err := Acquire(state); err == nil {
		t.Fatal("symlink singleton accepted")
	}
	if err := os.Remove(lockPath); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(lockPath, nil, 0644); err != nil {
		t.Fatal(err)
	}
	if _, err := Acquire(state); err == nil {
		t.Fatal("broad singleton file accepted")
	}
}

func TestOperatorAcquireRequiresRuntimeCreatedLock(t *testing.T) {
	state := filepath.Join(t.TempDir(), "state")
	if err := os.Mkdir(state, 0700); err != nil {
		t.Fatal(err)
	}
	lockPath := filepath.Join(state, "router.lock")
	if _, err := AcquireExisting(state); err == nil {
		t.Fatal("operator created a missing runtime lock")
	}
	if _, err := os.Lstat(lockPath); !os.IsNotExist(err) {
		t.Fatal("operator acquisition changed missing lock state")
	}
	runtimeLock, err := Acquire(state)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := AcquireExisting(state); err == nil {
		t.Fatal("operator acquired lock while runtime was active")
	}
	if err := runtimeLock.Close(); err != nil {
		t.Fatal(err)
	}
	operatorLock, err := AcquireExisting(state)
	if err != nil {
		t.Fatal("operator could not acquire stopped runtime lock")
	}
	operatorLock.Close()
}
