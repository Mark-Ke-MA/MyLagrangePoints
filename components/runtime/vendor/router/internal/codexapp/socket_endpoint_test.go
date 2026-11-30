package codexapp

import (
	"crypto/sha256"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"testing"
)

func TestSocketEndpoint(t *testing.T) {
	for _, scenario := range []string{"direct", "protected-link", "wrong-target", "missing-target", "regular-file", "broad-directory", "broad-socket", "target-link"} {
		t.Run(scenario, func(t *testing.T) {
			root, err := os.MkdirTemp("/private/tmp", "zsock-")
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { os.RemoveAll(root) })
			advertised := filepath.Join(root, "home", "control.sock")
			directory := filepath.Join(root, "daemon")
			for _, dir := range []string{filepath.Dir(advertised), directory} {
				if err := os.Mkdir(dir, 0700); err != nil {
					t.Fatal(err)
				}
			}
			target := filepath.Join(directory, fmt.Sprintf("%x", sha256.Sum256([]byte(advertised))))
			if scenario == "direct" {
				target = advertised
			}
			if scenario == "regular-file" {
				if err := os.WriteFile(target, nil, 0600); err != nil {
					t.Fatal(err)
				}
			} else if scenario != "missing-target" {
				listener, err := net.Listen("unix", target)
				if err != nil {
					t.Fatal(err)
				}
				defer listener.Close()
				if err := os.Chmod(target, 0600); err != nil {
					t.Fatal(err)
				}
			}
			linkTarget := target
			if scenario == "wrong-target" {
				linkTarget = filepath.Join(directory, "other-persona")
			}
			if scenario == "target-link" {
				if err := os.Rename(target, target+".real"); err != nil {
					t.Fatal(err)
				}
				if err := os.Symlink(target+".real", target); err != nil {
					t.Fatal(err)
				}
			}
			if scenario != "direct" {
				if err := os.Symlink(linkTarget, advertised); err != nil {
					t.Fatal(err)
				}
			}
			if scenario == "broad-directory" {
				if err := os.Chmod(directory, 0755); err != nil {
					t.Fatal(err)
				}
			}
			if scenario == "broad-socket" {
				if err := os.Chmod(target, 0666); err != nil {
					t.Fatal(err)
				}
			}
			got, err := resolveSocketInDirectory(advertised, directory)
			if scenario != "direct" && scenario != "protected-link" {
				if err == nil {
					t.Fatal("unsafe endpoint accepted")
				}
				return
			}
			if err != nil || got != target {
				t.Fatalf("resolve: %q %v", got, err)
			}
			conn, err := net.Dial("unix", got)
			if err != nil {
				t.Fatal(err)
			}
			conn.Close()
		})
	}
}
