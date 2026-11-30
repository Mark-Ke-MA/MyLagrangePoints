package laptopdeploy

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestManifestPinsConfigAndExecutable(t *testing.T) {
	root := t.TempDir()
	root, _ = filepath.EvalSymlinks(root)
	os.Mkdir(filepath.Join(root, "config"), 0700)
	cfg := filepath.Join(root, "config", "router.json")
	os.WriteFile(cfg, []byte("{}"), 0600)
	exe, _ := os.Executable()
	exe, _ = filepath.EvalSymlinks(exe)
	b, _ := os.ReadFile(exe)
	h := sha256.Sum256(b)
	c := sha256.Sum256([]byte("{}"))
	m := Manifest{1, root, cfg, hex.EncodeToString(c[:]), map[string]string{exe: hex.EncodeToString(h[:])}}
	path := filepath.Join(root, "config", "runtime-authorization.json")
	raw, _ := json.Marshal(m)
	os.WriteFile(path, raw, 0600)
	if err := Authorize(path, cfg); err != nil {
		t.Fatal(err)
	}
	os.WriteFile(cfg, []byte("{\"changed\":true}"), 0600)
	if Authorize(path, cfg) == nil {
		t.Fatal("changed config accepted")
	}
	os.WriteFile(cfg, []byte("{}"), 0600)
	m.Binaries[exe] = "bad"
	raw, _ = json.Marshal(m)
	os.WriteFile(path, raw, 0600)
	if Authorize(path, cfg) == nil {
		t.Fatal("changed binary accepted")
	}
}
