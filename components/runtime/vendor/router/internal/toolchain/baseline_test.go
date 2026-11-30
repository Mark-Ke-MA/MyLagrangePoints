package toolchain

import (
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func TestFilesystemRulesCoverCapabilityDomainsAndNarrowRuntimeDenies(t *testing.T) {
	home := "/Users/example"
	want := []FilesystemRule{
		{Path: "/opt/homebrew", Access: "read"},
		{Path: "/usr/local", Access: "read"},
		{Path: "/Library/Developer/CommandLineTools", Access: "read"},
		{Path: "/Library/Frameworks", Access: "read"},
		{Path: "/Library/Java/JavaVirtualMachines", Access: "read"},
		{Path: filepath.Join(home, ".pyenv"), Access: "read"},
		{Path: filepath.Join(home, ".bun"), Access: "read"},
		{Path: filepath.Join(home, ".local", "bin"), Access: "read"},
		{Path: filepath.Join(home, ".local", "share", "uv"), Access: "read"},
		{Path: filepath.Join(home, ".local", "bin", "codex"), Access: "deny"},
		{Path: filepath.Join(home, ".local", "bin", "codex-code-mode-host"), Access: "deny"},
		{Path: filepath.Join(home, ".local", "bin", "openclaw.bak"), Access: "deny"},
	}
	if got := FilesystemRules(home); !reflect.DeepEqual(got, want) {
		t.Fatalf("rules=%#v", got)
	}
}

func TestEnvironmentIsBroadDiscoverableScrubbedAndPersonaSeparated(t *testing.T) {
	home := "/Users/example"
	one := Environment(home, filepath.Join(home, ".codex-homes", "one"))
	two := Environment(home, filepath.Join(home, ".codex-homes", "two"))
	if len(one) != len(two) || len(one) < 10 {
		t.Fatalf("unexpected environments: %#v %#v", one, two)
	}
	wantPath := "PATH=" + strings.Join([]string{
		filepath.Join(home, ".pyenv", "shims"), filepath.Join(home, ".bun", "bin"),
		filepath.Join(home, ".local", "bin"), "/opt/homebrew/bin", "/opt/homebrew/sbin",
		"/usr/local/bin", "/Library/Developer/CommandLineTools/usr/bin",
		"/usr/bin", "/bin", "/usr/sbin", "/sbin",
	}, ":")
	if one[0] != "HOME="+home || one[1] != "CODEX_HOME="+filepath.Join(home, ".codex-homes", "one") ||
		one[2] != "LANG=en_US.UTF-8" || one[3] != wantPath || one[4] != "TMPDIR=/tmp" ||
		one[5] != "DEVELOPER_DIR=/Library/Developer/CommandLineTools" ||
		one[6] != "SDKROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk" {
		t.Fatalf("fixed environment prefix=%#v", one[:7])
	}
	for i, value := range one {
		if value == "" || strings.Contains(value, "\n") || strings.Contains(value, "\x00") {
			t.Fatalf("unsafe environment value at %d", i)
		}
	}
	if one[9] == two[9] || !strings.HasPrefix(one[9], "XDG_CACHE_HOME=/tmp/codex-tool-cache-") ||
		!strings.HasSuffix(one[9], "/xdg-cache") {
		t.Fatalf("cache isolation missing: %q %q", one[9], two[9])
	}
}

func TestEnvironmentPrefersRealCLTToolsBeforeSystemShims(t *testing.T) {
	environment := Environment("/Users/example", "/Users/example/.codex-homes/one")
	path := strings.TrimPrefix(environment[3], "PATH=")
	parts := strings.Split(path, ":")
	cltIndex, systemIndex := -1, -1
	for index, part := range parts {
		if part == "/Library/Developer/CommandLineTools/usr/bin" {
			cltIndex = index
		}
		if part == "/usr/bin" {
			systemIndex = index
		}
	}
	if cltIndex < 0 || systemIndex < 0 || cltIndex >= systemIndex {
		t.Fatalf("CLT tools do not precede system shims: %q", path)
	}
}
