package codexapp

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"syscall"

	"codex-persona-router/internal/securefs"
)

func resolveSocketEndpoint(path string) (string, error) {
	// Codex 0.162.1 uses a host-local protected socket, advertised through
	// a symlink in CODEX_HOME. Match upstream's canonical /tmp and path hash.
	root, err := filepath.EvalSymlinks("/tmp")
	if err != nil {
		return "", err
	}
	return resolveSocketInDirectory(path, filepath.Join(root, fmt.Sprintf("codex-daemon-%d", os.Geteuid())))
}

func ownedMode(info os.FileInfo, mode os.FileMode) bool {
	st, ok := info.Sys().(*syscall.Stat_t)
	return ok && st.Uid == uint32(os.Geteuid()) && info.Mode().Perm() == mode
}

func privateSocketDirectory(path string) error {
	if err := securefs.CheckNoSymlinkAncestors(path); err != nil {
		return err
	}
	info, err := os.Lstat(path)
	if err != nil {
		return err
	}
	if !info.IsDir() || !ownedMode(info, 0700) {
		return fmt.Errorf("canonical socket directory rejected")
	}
	return nil
}

func resolveSocketInDirectory(path, directory string) (string, error) {
	if err := privateSocketDirectory(filepath.Dir(path)); err != nil {
		return "", err
	}
	info, err := os.Lstat(path)
	if err != nil {
		return "", err
	}
	endpoint := path
	linked := info.Mode()&os.ModeSymlink != 0
	if linked {
		// Permit only the exact upstream target for this advertised path,
		// not arbitrary symlinks or another persona's socket.
		expected := filepath.Join(directory, fmt.Sprintf("%x", sha256.Sum256([]byte(filepath.Clean(path)))))
		endpoint, err = os.Readlink(path)
		if err != nil || endpoint != expected {
			return "", fmt.Errorf("canonical socket link rejected")
		}
		if err := privateSocketDirectory(directory); err != nil {
			return "", err
		}
		info, err = os.Lstat(endpoint)
		if err != nil {
			return "", err
		}
	}
	if info.Mode()&os.ModeSocket == 0 || (linked && !ownedMode(info, 0600)) {
		return "", fmt.Errorf("canonical socket rejected")
	}
	// Dial the checked physical endpoint, avoiding a second traversal of
	// the advertised symlink after validation.
	return endpoint, nil
}
