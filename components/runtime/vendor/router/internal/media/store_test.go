package media

import (
	"bytes"
	"codex-persona-router/internal/model"
	routerstore "codex-persona-router/internal/store"
	"errors"
	"image"
	"image/color"
	"image/jpeg"
	"image/png"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func pngImage(width, height int) []byte {
	img := image.NewRGBA(image.Rect(0, 0, width, height))
	img.Set(0, 0, color.RGBA{R: 1, G: 2, B: 3, A: 255})
	var b bytes.Buffer
	_ = png.Encode(&b, img)
	return b.Bytes()
}
func TestLeaseTTLQuotaAndSymlink(t *testing.T) {
	root := filepath.Join(t.TempDir(), "m")
	os.Mkdir(root, 0700)
	data := pngImage(1, 1)
	s, err := New(root, int64(len(data)*2-1), int64(len(data)+1), time.Second)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now()
	a, err := s.Put(data, now)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.Lease(a); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Put(data, now.Add(time.Millisecond)); err == nil {
		t.Fatal("quota should fail while leased")
	}
	if err := s.Sweep(now.Add(2 * time.Second)); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(a); err != nil {
		t.Fatal("leased file removed")
	}
	s.Release(a)
	if err := s.Sweep(now.Add(2 * time.Second)); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(a); !os.IsNotExist(err) {
		t.Fatal("expired file retained")
	}
	target := filepath.Join(root, "target")
	os.WriteFile(target, data, 0600)
	link := filepath.Join(root, "link")
	os.Symlink(target, link)
	if err := safeRemove(root, link); err == nil {
		t.Fatal("symlink accepted")
	}
}
func TestLeaseSurvivesRestart(t *testing.T) {
	base := t.TempDir()
	stateDir := filepath.Join(base, "state")
	mediaDir := filepath.Join(base, "media")
	os.Mkdir(stateDir, 0700)
	os.Mkdir(mediaDir, 0700)
	db := filepath.Join(stateDir, "r.db")
	key := make([]byte, 32)
	ledger, err := routerstore.Open(db, "p", key)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now()
	data := pngImage(1, 1)
	s, err := NewWithLedgerPolicy(mediaDir, int64(len(data)*10), int64(len(data)*2), time.Second, 3*time.Second, ledger)
	if err != nil {
		t.Fatal(err)
	}
	path, err := s.Put(data, now)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.LeaseAt(path, now); err != nil {
		t.Fatal(err)
	}
	ledger.Close()
	ledger, err = routerstore.Open(db, "p", key)
	if err != nil {
		t.Fatal(err)
	}
	defer ledger.Close()
	restarted, err := NewWithLedgerPolicy(mediaDir, int64(len(data)*10), int64(len(data)*2), time.Second, 3*time.Second, ledger)
	if err != nil {
		t.Fatal(err)
	}
	if err := restarted.Sweep(now.Add(2 * time.Second)); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(path); err != nil {
		t.Fatal("active lease lost on restart")
	}
	if err := restarted.RenewAt(path, now.Add(2*time.Second)); err != nil {
		t.Fatal(err)
	}
	if err := restarted.Sweep(now.Add(4 * time.Second)); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(path); err != nil {
		t.Fatal("renewed lease expired early")
	}
	if err := restarted.Sweep(now.Add(6 * time.Second)); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Fatal("hard-expired lease retained forever")
	}
}
func TestSafeRemoveRejectsDotDotPrefixEscape(t *testing.T) {
	base := t.TempDir()
	root := filepath.Join(base, "media")
	escape := filepath.Join(base, "media-escape")
	if err := os.Mkdir(root, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(escape, 0700); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(escape, "image")
	if err := os.WriteFile(target, pngImage(1, 1), 0600); err != nil {
		t.Fatal(err)
	}
	if err := safeRemove(root, target); err == nil {
		t.Fatal("dot-dot prefix escape accepted")
	}
	if _, err := os.Stat(target); err != nil {
		t.Fatal("escaped target was removed")
	}
}
func TestRealJPEGAndTruncatedHeaderValidation(t *testing.T) {
	img := image.NewRGBA(image.Rect(0, 0, 2, 2))
	var b bytes.Buffer
	if err := jpeg.Encode(&b, img, nil); err != nil {
		t.Fatal(err)
	}
	if err := validateImage(b.Bytes()); err != nil {
		t.Fatalf("real jpeg rejected: %v", err)
	}
	if err := validateImage([]byte{0x89, 'P', 'N', 'G', 13, 10, 26, 10}); err == nil {
		t.Fatal("fake header accepted")
	}
}

func TestQueuedReferenceSurvivesUncertainBarrierQuotaSweepAndRestart(t *testing.T) {
	base := t.TempDir()
	stateDir, mediaDir := filepath.Join(base, "state"), filepath.Join(base, "media")
	if err := os.Mkdir(stateDir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(mediaDir, 0700); err != nil {
		t.Fatal(err)
	}
	db := filepath.Join(stateDir, "router.db")
	key := bytes.Repeat([]byte{2}, 32)
	ledger, err := routerstore.Open(db, "p", key)
	if err != nil {
		t.Fatal(err)
	}
	if err := ledger.InitMain("thread"); err != nil {
		t.Fatal(err)
	}
	now := time.Now()
	data := pngImage(2, 2)
	cache, err := NewWithLedgerPolicy(mediaDir, int64(len(data)), int64(len(data)), time.Second, 3*time.Second, ledger)
	if err != nil {
		t.Fatal(err)
	}
	first, err := ledger.Enqueue("fake", "a", "first", "main", []byte("x"), nil)
	if err != nil {
		t.Fatal(err)
	}
	acquired, _ := ledger.Acquire("worker", time.Minute)
	if acquired.ID != first.ID {
		t.Fatal("first job not acquired")
	}
	if err := ledger.Transition(first.ID, []model.State{model.Leased}, model.Submitted, "", nil); err != nil {
		t.Fatal(err)
	}
	if err := ledger.Recover(); err != nil {
		t.Fatal(err)
	}
	path, err := cache.Put(data, now)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := ledger.Enqueue("fake", "a", "second", "main", []byte("image"), nil, path); err != nil {
		t.Fatal(err)
	}
	if _, err := cache.Put(data, now.Add(time.Millisecond)); err == nil {
		t.Fatal("quota evicted durable queued media")
	}
	if err := cache.Sweep(now.Add(2 * time.Second)); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(path); err != nil {
		t.Fatal("TTL removed durable queued media")
	}
	ledger.Close()
	ledger, err = routerstore.Open(db, "p", key)
	if err != nil {
		t.Fatal(err)
	}
	defer ledger.Close()
	restarted, err := NewWithLedgerPolicy(mediaDir, int64(len(data)), int64(len(data)), time.Second, 3*time.Second, ledger)
	if err != nil {
		t.Fatal(err)
	}
	if err := restarted.Sweep(now.Add(10 * time.Second)); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(path); err != nil {
		t.Fatal("restart lost durable queued media")
	}
	if _, err := ledger.Acquire("worker", time.Minute); !errors.Is(err, model.ErrNoWork) {
		t.Fatal("uncertain predecessor did not remain a queue barrier")
	}
}

func TestOrphanRecoveryAndLedgerMismatchPolicy(t *testing.T) {
	base := t.TempDir()
	stateDir, mediaDir := filepath.Join(base, "state"), filepath.Join(base, "media")
	if err := os.Mkdir(stateDir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(mediaDir, 0700); err != nil {
		t.Fatal(err)
	}
	ledger, err := routerstore.Open(filepath.Join(stateDir, "router.db"), "p", bytes.Repeat([]byte{3}, 32))
	if err != nil {
		t.Fatal(err)
	}
	defer ledger.Close()
	data := pngImage(1, 1)
	cache, err := NewWithLedger(mediaDir, int64(len(data)*4), int64(len(data)*2), time.Second, ledger)
	if err != nil {
		t.Fatal(err)
	}
	orphan, err := cache.Put(data, time.Now().Add(-2*time.Second))
	if err != nil {
		t.Fatal(err)
	}
	if err := cache.Sweep(time.Now()); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(orphan); !os.IsNotExist(err) {
		t.Fatal("registered orphan was not reclaimed")
	}
	unregistered := filepath.Join(mediaDir, "unregistered.img")
	if err := os.WriteFile(unregistered, data, 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := NewWithLedger(mediaDir, int64(len(data)*4), int64(len(data)*2), time.Second, ledger); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(unregistered); !os.IsNotExist(err) {
		t.Fatal("unregistered regular file not deterministically removed")
	}
	outside := filepath.Join(base, "outside")
	if err := os.WriteFile(outside, data, 0600); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(mediaDir, "unregistered-link")
	if err := os.Symlink(outside, link); err != nil {
		t.Fatal(err)
	}
	if _, err := NewWithLedger(mediaDir, int64(len(data)*4), int64(len(data)*2), time.Second, ledger); err == nil {
		t.Fatal("unregistered symlink was followed or removed")
	}
	if _, err := os.Stat(outside); err != nil {
		t.Fatal("symlink target was changed")
	}
	if err := os.Remove(link); err != nil {
		t.Fatal(err)
	}
	path, err := cache.Put(data, time.Now())
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte("corrupt"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := NewWithLedger(mediaDir, int64(len(data)*4), int64(len(data)*2), time.Second, ledger); err == nil {
		t.Fatal("ledger/file size or decode mismatch accepted")
	}
}
