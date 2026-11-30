// Package laptopdeploy is an independent local-owner deployment gate.
// It does not alter the HomeHost release authority or accept its approvals.
package laptopdeploy

import (
	"codex-persona-router/internal/securefs"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
)

type Manifest struct {
	Schema       int               `json:"schema"`
	Root         string            `json:"root"`
	Config       string            `json:"config"`
	ConfigSHA256 string            `json:"config_sha256"`
	Binaries     map[string]string `json:"binaries"`
}

func Authorize(path, config string) error {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return err
	}
	var m Manifest
	if json.Unmarshal(raw, &m) != nil || m.Schema != 1 || !filepath.IsAbs(m.Root) || filepath.Clean(m.Root) != m.Root {
		return fmt.Errorf("deployment manifest rejected")
	}
	if path != filepath.Join(m.Root, "config", "runtime-authorization.json") || config != m.Config || config != filepath.Join(m.Root, "config", "router.json") {
		return fmt.Errorf("deployment path rejected")
	}
	data, err := securefs.LoadPrivate(config)
	if err != nil {
		return err
	}
	h := sha256.Sum256(data)
	if hex.EncodeToString(h[:]) != m.ConfigSHA256 {
		return fmt.Errorf("configuration changed; prepare again")
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	exe, err = filepath.EvalSymlinks(exe)
	if err != nil {
		return err
	}
	expected, ok := m.Binaries[exe]
	if !ok {
		return fmt.Errorf("unregistered executable")
	}
	data, err = os.ReadFile(exe)
	if err != nil {
		return err
	}
	h = sha256.Sum256(data)
	if expected != hex.EncodeToString(h[:]) {
		return fmt.Errorf("executable changed")
	}
	return nil
}
