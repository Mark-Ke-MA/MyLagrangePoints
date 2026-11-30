package telegram

import (
	"context"
	"encoding/json"
	"fmt"
	"path/filepath"
	"sync"

	"codex-persona-router/internal/securefs"
)

type FileCheckpoint struct {
	mu   sync.Mutex
	path string
}

func NewFileCheckpoint(path string) (*FileCheckpoint, error) {
	if !filepath.IsAbs(path) || filepath.Base(path) == "." {
		return nil, fmt.Errorf("checkpoint path must be absolute")
	}
	if err := securefs.EnsurePrivateDir(filepath.Dir(path)); err != nil {
		return nil, err
	}
	return &FileCheckpoint{path: path}, nil
}

func (f *FileCheckpoint) Load(context.Context) (int64, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	b, found, err := securefs.LoadPrivateMaybe(f.path, 4096)
	if err != nil {
		return 0, err
	}
	if !found {
		return 0, nil
	}
	defer securefs.Zero(b)
	var v struct {
		Next int64 `json:"next_update_id"`
	}
	if json.Unmarshal(b, &v) != nil || v.Next < 0 {
		return 0, fmt.Errorf("invalid telegram checkpoint")
	}
	return v.Next, nil
}

func (f *FileCheckpoint) Commit(_ context.Context, next int64) error {
	if next < 0 {
		return fmt.Errorf("invalid telegram checkpoint")
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	var current int64
	if b, found, err := securefs.LoadPrivateMaybe(f.path, 4096); err == nil && found {
		defer securefs.Zero(b)
		var v struct {
			Next int64 `json:"next_update_id"`
		}
		if json.Unmarshal(b, &v) != nil {
			return fmt.Errorf("invalid telegram checkpoint")
		}
		current = v.Next
	} else if err != nil {
		return err
	}
	if next < current {
		return fmt.Errorf("telegram checkpoint regression")
	}
	b, _ := json.Marshal(struct {
		Next int64 `json:"next_update_id"`
	}{next})
	return securefs.AtomicPrivateWrite(f.path, b)
}
