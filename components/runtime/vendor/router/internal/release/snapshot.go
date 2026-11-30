package release

import (
	"bytes"
	"codex-persona-router/internal/securefs"
	"codex-persona-router/internal/singleton"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"syscall"
)

type SnapshotManifest struct {
	SchemaVersion  int            `json:"schema_version"`
	Persona        string         `json:"persona"`
	SnapshotID     string         `json:"snapshot_id"`
	ReleaseID      string         `json:"release_id"`
	ApprovalSHA256 string         `json:"approval_sha256"`
	Files          []SnapshotFile `json:"files"`
}

type SnapshotFile struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
	Size   int64  `json:"size"`
	Mode   uint32 `json:"mode"`
}

// SnapshotState creates a complete offline state bundle. The singleton lock is
// acquired first, unexpected special files are rejected, and the only source
// mutation is verified SQLite checkpoint/journal normalization. Residual
// WAL/SHM sidecars are copied, never unlinked by this code. It is intentionally
// not a hot-backup mechanism.
func SnapshotState(approvalPath, snapshotID string) (string, error) {
	_, auth, err := LoadApproval(approvalPath)
	if err != nil {
		return "", err
	}
	if !releaseIDPattern.MatchString(snapshotID) {
		return "", fmt.Errorf("snapshot identifier rejected")
	}
	lock, err := singleton.Acquire(auth.StateDir)
	if err != nil {
		return "", fmt.Errorf("state snapshot requires stopped router")
	}
	defer lock.Close()
	if err := prepareSQLiteSnapshot(auth.Database); err != nil {
		return "", err
	}
	root, err := snapshotRoot(auth.Persona)
	if err != nil {
		return "", err
	}
	if err := securefs.EnsurePrivateDir(root); err != nil {
		return "", err
	}
	target := filepath.Join(root, snapshotID)
	if err := os.Mkdir(target, 0700); err != nil {
		return "", fmt.Errorf("snapshot target rejected")
	}
	success := false
	defer func() {
		if !success {
			_ = os.RemoveAll(target)
		}
	}()
	files, err := copyStateTree(auth, target)
	if err != nil {
		return "", err
	}
	approvalDigest, err := hashProtected(approvalPath)
	if err != nil {
		return "", err
	}
	manifest := SnapshotManifest{
		SchemaVersion: SchemaVersion, Persona: auth.Persona, SnapshotID: snapshotID,
		ReleaseID: auth.ReleaseID, ApprovalSHA256: approvalDigest, Files: files,
	}
	raw, err := json.MarshalIndent(manifest, "", "  ")
	if err != nil {
		return "", err
	}
	raw = append(raw, '\n')
	defer securefs.Zero(raw)
	manifestPath := filepath.Join(target, "snapshot-manifest.json")
	if err := securefs.AtomicPrivateWrite(manifestPath, raw); err != nil {
		return "", err
	}
	if err := verifySnapshot(auth, approvalPath, target); err != nil {
		return "", err
	}
	success = true
	return target, nil
}

func prepareSQLiteSnapshot(database string) error {
	if err := securefs.CheckPrivateFile(database, false); err != nil {
		return fmt.Errorf("snapshot database rejected")
	}
	checkpoint, err := runSQLiteCheck(database, "PRAGMA wal_checkpoint(TRUNCATE);")
	if err != nil || checkpoint != "0|0|0" {
		return fmt.Errorf("snapshot database checkpoint rejected")
	}
	integrity, err := runSQLiteCheck(database, "PRAGMA quick_check;")
	if err != nil || integrity != "ok" {
		return fmt.Errorf("snapshot database integrity rejected")
	}
	journalMode, err := runSQLiteCheck(database, "PRAGMA journal_mode=DELETE;")
	if err != nil || strings.ToLower(journalMode) != "delete" {
		return fmt.Errorf("snapshot database journal normalization rejected")
	}
	return nil
}

func runSQLiteCheck(database, statement string) (string, error) {
	command := exec.Command("/usr/bin/sqlite3", "-batch", database, statement)
	var output bytes.Buffer
	command.Stdout = &output
	command.Stderr = &output
	if err := command.Run(); err != nil {
		return "", err
	}
	if output.Len() > 4096 {
		return "", fmt.Errorf("SQLite check output rejected")
	}
	return strings.TrimSpace(output.String()), nil
}

func VerifyStateSnapshot(approvalPath, snapshotPath string) error {
	_, auth, err := LoadApproval(approvalPath)
	if err != nil {
		return err
	}
	root, err := snapshotRoot(auth.Persona)
	if err != nil || !within(root, snapshotPath) || filepath.Dir(snapshotPath) != root {
		return fmt.Errorf("snapshot path rejected")
	}
	return verifySnapshot(auth, approvalPath, snapshotPath)
}

func copyStateTree(auth Authorization, target string) ([]SnapshotFile, error) {
	var files []SnapshotFile
	err := filepath.Walk(auth.StateDir, func(path string, info os.FileInfo, walkErr error) error {
		if walkErr != nil {
			return fmt.Errorf("state walk rejected")
		}
		rel, err := filepath.Rel(auth.StateDir, path)
		if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
			return fmt.Errorf("state path escaped")
		}
		if rel == "." {
			return nil
		}
		if info.Mode()&os.ModeSymlink != 0 {
			return fmt.Errorf("state symlink rejected")
		}
		if path == filepath.Join(auth.StateDir, "router.lock") ||
			path == filepath.Join(auth.StateDir, "router.pid") {
			if !info.Mode().IsRegular() {
				return fmt.Errorf("state lock rejected")
			}
			return nil
		}
		if path == auth.HealthSocket {
			if info.Mode()&os.ModeSocket == 0 {
				return fmt.Errorf("health endpoint rejected")
			}
			return nil
		}
		if path == auth.Database+"-wal" || path == auth.Database+"-shm" {
			if !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 {
				return fmt.Errorf("snapshot SQLite sidecar rejected")
			}
			// prepareSQLiteSnapshot has already proved a complete checkpoint,
			// quick_check and DELETE journal mode. macOS SQLite can leave
			// transient sidecar files behind after that normalization; they
			// are neither part of the consistent snapshot nor removed here.
			return nil
		}
		if info.IsDir() {
			if info.Mode().Perm()&0077 != 0 {
				return fmt.Errorf("state directory mode rejected")
			}
			return os.Mkdir(filepath.Join(target, rel), 0700)
		}
		if !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 {
			return fmt.Errorf("state special file rejected")
		}
		destination := filepath.Join(target, rel)
		digest, size, err := copyStableRegular(path, destination)
		if err != nil {
			return err
		}
		files = append(files, SnapshotFile{
			Path: filepath.ToSlash(rel), SHA256: digest, Size: size,
			Mode: uint32(info.Mode().Perm()),
		})
		return nil
	})
	if err != nil {
		return nil, err
	}
	sort.Slice(files, func(i, j int) bool { return files[i].Path < files[j].Path })
	return files, nil
}

func copyStableRegular(source, destination string) (string, int64, error) {
	fd, err := syscall.Open(source, syscall.O_RDONLY|syscall.O_CLOEXEC|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return "", 0, fmt.Errorf("snapshot source rejected")
	}
	input := os.NewFile(uintptr(fd), source)
	defer input.Close()
	before, err := input.Stat()
	if err != nil || !before.Mode().IsRegular() || before.Mode().Perm()&0077 != 0 {
		return "", 0, fmt.Errorf("snapshot source rejected")
	}
	output, err := os.OpenFile(destination, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return "", 0, fmt.Errorf("snapshot destination rejected")
	}
	hash := sha256.New()
	written, copyErr := io.Copy(io.MultiWriter(output, hash), input)
	syncErr := output.Sync()
	closeErr := output.Close()
	after, statErr := input.Stat()
	if copyErr != nil || syncErr != nil || closeErr != nil || statErr != nil ||
		!os.SameFile(before, after) || before.Size() != after.Size() || written != after.Size() {
		_ = os.Remove(destination)
		return "", 0, fmt.Errorf("state changed during snapshot")
	}
	return hex.EncodeToString(hash.Sum(nil)), written, nil
}

func verifySnapshot(auth Authorization, approvalPath, snapshotPath string) error {
	info, err := os.Lstat(snapshotPath)
	if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 || info.Mode().Perm() != 0700 {
		return fmt.Errorf("snapshot directory rejected")
	}
	raw, err := securefs.LoadPrivate(filepath.Join(snapshotPath, "snapshot-manifest.json"))
	if err != nil {
		return fmt.Errorf("snapshot manifest rejected")
	}
	defer securefs.Zero(raw)
	var manifest SnapshotManifest
	if strictJSON(raw, &manifest) != nil || manifest.SchemaVersion != SchemaVersion ||
		manifest.Persona != auth.Persona || manifest.ReleaseID != auth.ReleaseID ||
		manifest.SnapshotID != filepath.Base(snapshotPath) ||
		!releaseIDPattern.MatchString(manifest.SnapshotID) {
		return fmt.Errorf("snapshot manifest rejected")
	}
	approvalDigest, err := hashProtected(approvalPath)
	if err != nil || approvalDigest != manifest.ApprovalSHA256 {
		return fmt.Errorf("snapshot approval mismatch")
	}
	seen := map[string]bool{}
	for _, file := range manifest.Files {
		if file.Path == "" || filepath.IsAbs(file.Path) || filepath.Clean(file.Path) != file.Path ||
			strings.HasPrefix(file.Path, "..") || seen[file.Path] || !validDigest(file.SHA256) ||
			file.Mode&0077 != 0 {
			return fmt.Errorf("snapshot inventory rejected")
		}
		seen[file.Path] = true
		path := filepath.Join(snapshotPath, filepath.FromSlash(file.Path))
		info, err := os.Lstat(path)
		if err != nil || !info.Mode().IsRegular() || info.Mode()&os.ModeSymlink != 0 ||
			info.Mode().Perm() != os.FileMode(file.Mode) || info.Size() != file.Size {
			return fmt.Errorf("snapshot file rejected")
		}
		digest, err := hashSnapshotFile(path)
		if err != nil || digest != file.SHA256 {
			return fmt.Errorf("snapshot hash mismatch")
		}
	}
	return filepath.Walk(snapshotPath, func(path string, info os.FileInfo, walkErr error) error {
		if walkErr != nil {
			return fmt.Errorf("snapshot walk rejected")
		}
		rel, _ := filepath.Rel(snapshotPath, path)
		if info.IsDir() {
			if info.Mode()&os.ModeSymlink != 0 || info.Mode().Perm() != 0700 {
				return fmt.Errorf("snapshot directory mode rejected")
			}
			return nil
		}
		if rel == "snapshot-manifest.json" {
			return nil
		}
		if !seen[filepath.ToSlash(rel)] {
			return fmt.Errorf("unregistered snapshot file rejected")
		}
		return nil
	})
}

func hashSnapshotFile(path string) (string, error) {
	fd, err := syscall.Open(path, syscall.O_RDONLY|syscall.O_CLOEXEC|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return "", err
	}
	file := os.NewFile(uintptr(fd), path)
	defer file.Close()
	before, err := file.Stat()
	if err != nil || !before.Mode().IsRegular() || before.Mode().Perm()&0077 != 0 {
		return "", fmt.Errorf("snapshot file rejected")
	}
	hash := sha256.New()
	written, err := io.Copy(hash, file)
	if err != nil {
		return "", err
	}
	after, err := file.Stat()
	if err != nil || !os.SameFile(before, after) || before.Size() != after.Size() || written != after.Size() {
		return "", fmt.Errorf("snapshot file changed")
	}
	return hex.EncodeToString(hash.Sum(nil)), nil
}

func snapshotRoot(persona string) (string, error) {
	home, err := canonicalHome()
	if err != nil {
		return "", err
	}
	return filepath.Join(home, ".codex-router", "state-snapshots", persona), nil
}
