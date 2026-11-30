package media

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"image"
	_ "image/jpeg"
	_ "image/png"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"

	"codex-persona-router/internal/model"
	"codex-persona-router/internal/securefs"
)

type entry struct {
	path                               string
	size                               int64
	created, expires, leaseHardExpires time.Time
	leases, references                 int
}
type Ledger interface {
	RegisterMedia(string, int64, time.Time, time.Time) error
	ChangeMediaLease(string, int, time.Time) error
	ExpireMediaLease(string, time.Time) error
	DeleteMedia(string) error
	MediaRecords() ([]model.MediaRecord, error)
}
type Store struct {
	mu             sync.Mutex
	root           string
	quota, maxFile int64
	ttl            time.Duration
	hardLease      time.Duration
	items          map[string]*entry
	ledger         Ledger
}

func New(root string, quota, maxFile int64, ttl time.Duration) (*Store, error) {
	return NewWithLedgerPolicy(root, quota, maxFile, ttl, 10*time.Minute, nil)
}
func NewWithLedger(root string, quota, maxFile int64, ttl time.Duration, ledger Ledger) (*Store, error) {
	return NewWithLedgerPolicy(root, quota, maxFile, ttl, 10*time.Minute, ledger)
}
func NewWithLedgerPolicy(root string, quota, maxFile int64, ttl, hardLease time.Duration, ledger Ledger) (*Store, error) {
	if quota <= 0 || maxFile <= 0 || maxFile > quota || ttl <= 0 || hardLease <= 0 {
		return nil, fmt.Errorf("invalid media policy")
	}
	if err := securefs.EnsurePrivateDir(root); err != nil {
		return nil, err
	}
	s := &Store{root: root, quota: quota, maxFile: maxFile, ttl: ttl, hardLease: hardLease, items: map[string]*entry{}, ledger: ledger}
	if ledger != nil {
		records, err := ledger.MediaRecords()
		if err != nil {
			return nil, err
		}
		for _, r := range records {
			if filepath.Base(r.RelativePath) != r.RelativePath {
				return nil, fmt.Errorf("unsafe media ledger path")
			}
			path := filepath.Join(root, r.RelativePath)
			info, err := os.Lstat(path)
			if err != nil || !info.Mode().IsRegular() || info.Mode()&os.ModeSymlink != 0 ||
				info.Mode().Perm()&0077 != 0 || info.Size() != r.Size {
				return nil, fmt.Errorf("media ledger/file mismatch")
			}
			raw, found, err := securefs.LoadPrivateMaybe(path, s.maxFile)
			if err != nil || !found || int64(len(raw)) != r.Size || validateImage(raw) != nil {
				securefs.Zero(raw)
				return nil, fmt.Errorf("media ledger/file mismatch")
			}
			securefs.Zero(raw)
			s.items[r.RelativePath] = &entry{path: path, size: r.Size, created: time.UnixMilli(r.CreatedMS), expires: time.UnixMilli(r.ExpiresMS), leases: r.Leases, references: r.References, leaseHardExpires: time.UnixMilli(r.LeaseHardExpiresMS)}
		}
	}
	entries, err := os.ReadDir(root)
	if err != nil {
		return nil, err
	}
	for _, item := range entries {
		if _, registered := s.items[item.Name()]; registered {
			continue
		}
		path := filepath.Join(root, item.Name())
		info, err := os.Lstat(path)
		if err != nil || info.Mode()&os.ModeSymlink != 0 || !info.Mode().IsRegular() {
			return nil, fmt.Errorf("unsafe unregistered media entry")
		}
		if err := safeRemove(root, path); err != nil {
			return nil, err
		}
	}
	return s, nil
}
func (s *Store) Put(data []byte, now time.Time) (string, error) {
	if int64(len(data)) > s.maxFile {
		return "", fmt.Errorf("media too large")
	}
	if err := validateImage(data); err != nil {
		return "", err
	}
	b := make([]byte, 16)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	name := hex.EncodeToString(b) + ".img"
	path := filepath.Join(s.root, name)
	if err := securefs.AtomicPrivateWrite(path, data); err != nil {
		return "", err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.ledger != nil {
		if err := s.ledger.RegisterMedia(name, int64(len(data)), now, now.Add(s.ttl)); err != nil {
			_ = os.Remove(path)
			return "", err
		}
	}
	s.items[name] = &entry{path: path, size: int64(len(data)), created: now, expires: now.Add(s.ttl)}
	if err := s.enforce(); err != nil {
		delete(s.items, name)
		_ = os.Remove(path)
		if s.ledger != nil {
			_ = s.ledger.DeleteMedia(name)
		}
		return "", err
	}
	if _, retained := s.items[name]; !retained {
		return "", fmt.Errorf("media quota exceeded")
	}
	return path, nil
}
func validateImage(data []byte) error {
	cfg, format, err := image.DecodeConfig(bytes.NewReader(data))
	if err != nil || (format != "png" && format != "jpeg") {
		return fmt.Errorf("unsupported image bytes")
	}
	if cfg.Width < 1 || cfg.Height < 1 || cfg.Width > 8192 || cfg.Height > 8192 || int64(cfg.Width)*int64(cfg.Height) > 40_000_000 {
		return fmt.Errorf("unsafe image dimensions")
	}
	decoded, actual, err := image.Decode(bytes.NewReader(data))
	if err != nil || actual != format || decoded.Bounds().Dx() != cfg.Width || decoded.Bounds().Dy() != cfg.Height {
		return fmt.Errorf("invalid image payload")
	}
	return nil
}
func (s *Store) Lease(path string) error {
	return s.LeaseAt(path, time.Now())
}
func (s *Store) LeaseAt(path string, now time.Time) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	e, ok := s.items[filepath.Base(path)]
	if !ok || e.path != path {
		return os.ErrNotExist
	}
	hardExpiry := now.Add(s.hardLease)
	if s.ledger != nil {
		if err := s.ledger.ChangeMediaLease(filepath.Base(path), 1, hardExpiry); err != nil {
			return err
		}
	}
	e.leases++
	e.leaseHardExpires = hardExpiry
	return nil
}
func (s *Store) Renew(path string) error { return s.RenewAt(path, time.Now()) }
func (s *Store) RenewAt(path string, now time.Time) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	e, ok := s.items[filepath.Base(path)]
	if !ok || e.path != path || e.leases == 0 {
		return os.ErrNotExist
	}
	hardExpiry := now.Add(s.hardLease)
	if s.ledger != nil {
		if err := s.ledger.ChangeMediaLease(filepath.Base(path), 0, hardExpiry); err != nil {
			return err
		}
	}
	e.leaseHardExpires = hardExpiry
	return nil
}
func (s *Store) Release(path string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if e := s.items[filepath.Base(path)]; e != nil && e.leases > 0 {
		if s.ledger != nil {
			if s.ledger.ChangeMediaLease(filepath.Base(path), -1, time.Time{}) != nil {
				return
			}
		}
		e.leases--
		if e.leases == 0 {
			e.leaseHardExpires = time.Time{}
		}
	}
}
func (s *Store) Sweep(now time.Time) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.refreshReferences(); err != nil {
		return err
	}
	for n, e := range s.items {
		if e.leases > 0 && !e.leaseHardExpires.IsZero() && !now.Before(e.leaseHardExpires) {
			if s.ledger != nil {
				if err := s.ledger.ExpireMediaLease(filepath.Base(e.path), now); err != nil {
					return err
				}
			}
			e.leases = 0
			e.leaseHardExpires = time.Time{}
		}
		if e.leases == 0 && e.references == 0 && !now.Before(e.expires) {
			if err := s.remove(e); err != nil {
				return err
			}
			delete(s.items, n)
		}
	}
	return s.enforce()
}
func (s *Store) enforce() error {
	if err := s.refreshReferences(); err != nil {
		return err
	}
	var total int64
	var candidates []*entry
	for _, e := range s.items {
		total += e.size
		if e.leases == 0 && e.references == 0 {
			candidates = append(candidates, e)
		}
	}
	sort.Slice(candidates, func(i, j int) bool { return candidates[i].created.Before(candidates[j].created) })
	for _, e := range candidates {
		if total <= s.quota {
			break
		}
		if err := s.remove(e); err != nil {
			return err
		}
		delete(s.items, filepath.Base(e.path))
		total -= e.size
	}
	if total > s.quota {
		return fmt.Errorf("quota held by active references")
	}
	return nil
}

func (s *Store) refreshReferences() error {
	if s.ledger == nil {
		return nil
	}
	records, err := s.ledger.MediaRecords()
	if err != nil {
		return err
	}
	for _, record := range records {
		item := s.items[record.RelativePath]
		if item == nil {
			return fmt.Errorf("media ledger/cache mismatch")
		}
		item.references = record.References
	}
	return nil
}

func (s *Store) remove(e *entry) error {
	if err := safeRemove(s.root, e.path); err != nil {
		return err
	}
	if s.ledger != nil {
		return s.ledger.DeleteMedia(filepath.Base(e.path))
	}
	return nil
}
func safeRemove(root, path string) error {
	info, err := os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	if info.Mode()&os.ModeSymlink != 0 {
		return fmt.Errorf("refuse symlink")
	}
	rel, err := filepath.Rel(root, path)
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) || filepath.IsAbs(rel) {
		return fmt.Errorf("path escaped media root")
	}
	return os.Remove(path)
}
