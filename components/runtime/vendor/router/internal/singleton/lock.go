package singleton

import (
	"codex-persona-router/internal/securefs"
	"fmt"
	"os"
	"path/filepath"
	"syscall"
)

type Lock struct{ file *os.File }

func Acquire(stateDir string) (*Lock, error) {
	if err := securefs.EnsurePrivateDir(stateDir); err != nil {
		return nil, err
	}
	return acquire(stateDir, true)
}

// AcquireExisting is the operator boundary. It proves the runtime created the
// lock before manual control and never silently manufactures missing runtime
// state.
func AcquireExisting(stateDir string) (*Lock, error) {
	if err := securefs.EnsurePrivateDir(stateDir); err != nil {
		return nil, err
	}
	return acquire(stateDir, false)
}

func acquire(stateDir string, create bool) (*Lock, error) {
	path := filepath.Join(stateDir, "router.lock")
	flags := syscall.O_RDWR | syscall.O_CLOEXEC | syscall.O_NOFOLLOW
	if create {
		flags |= syscall.O_CREAT
	}
	fd, err := syscall.Open(path, flags, 0600)
	if err != nil {
		return nil, fmt.Errorf("singleton lock open rejected")
	}
	file := os.NewFile(uintptr(fd), path)
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 {
		file.Close()
		return nil, fmt.Errorf("singleton lock file rejected")
	}
	if err := syscall.Flock(fd, syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		file.Close()
		return nil, fmt.Errorf("persona router already active")
	}
	return &Lock{file: file}, nil
}

func (l *Lock) Close() error {
	if l == nil || l.file == nil {
		return nil
	}
	fd := int(l.file.Fd())
	_ = syscall.Flock(fd, syscall.LOCK_UN)
	err := l.file.Close()
	l.file = nil
	return err
}
