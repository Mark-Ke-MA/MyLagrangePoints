package ownerpolicy

import (
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

type policyFixture struct {
	home, policyRoot                          string
	writableDraft, writableApplied            string
	readableDraft, readableApplied            string
	writableRoot, readableRoot, alternateRoot string
	externalReadableRoot                      string
}

func fixture(t *testing.T) policyFixture {
	t.Helper()
	home := filepath.Join(t.TempDir(), "home")
	policyRoot := filepath.Join(home, ".codex-owner-policy", "test-beta")
	f := policyFixture{
		home: home, policyRoot: policyRoot,
		writableDraft:        filepath.Join(policyRoot, "extra-writable-roots.txt"),
		writableApplied:      filepath.Join(policyRoot, "applied-roots.txt"),
		readableDraft:        filepath.Join(policyRoot, "extra-readable-roots.txt"),
		readableApplied:      filepath.Join(policyRoot, "applied-readable-roots.txt"),
		writableRoot:         filepath.Join(home, "Desktop", "ClawSpace"),
		readableRoot:         filepath.Join(home, ".codex-homes", "test-beta", "skills", ".system", "openai-docs"),
		alternateRoot:        filepath.Join(home, "alternate"),
		externalReadableRoot: filepath.Join(filepath.Dir(home), "system-capability"),
	}
	for _, dir := range []string{f.policyRoot, f.writableRoot, f.readableRoot, f.alternateRoot, f.externalReadableRoot} {
		if err := os.MkdirAll(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	return f
}

func baseConfig() []byte {
	return []byte("[marketplaces.openai-primary-runtime]\n" +
		"source_type = \"local\"\n" +
		"source = \"/Users/example/runtime\"\n" +
		"[plugins.\"pdf@openai-primary-runtime\"]\n" +
		"enabled = true\n" +
		"[plugins.\"presentations@openai-primary-runtime\"]\n" +
		"enabled = true\n" +
		"[permissions.persona-standard.workspace_roots]\n" +
		WritableBeginMarker + "\n" + WritableEndMarker + "\n" +
		"[permissions.persona-standard.filesystem]\n" +
		`":minimal" = "read"` + "\n" +
		ReadableBeginMarker + "\n" + ReadableEndMarker + "\n")
}

func TestParseAndRenderOwnerRootsByAccess(t *testing.T) {
	f := fixture(t)
	writable, err := Parse([]byte("# reviewed\n"+f.writableRoot+"\n"), f.home, f.policyRoot)
	if err != nil || len(writable) != 1 || writable[0] != f.writableRoot {
		t.Fatalf("writable=%v err=%v", writable, err)
	}
	readable, err := ParseReadable([]byte(f.externalReadableRoot+"\n"), f.home, f.policyRoot)
	if err != nil || len(readable) != 1 || readable[0] != f.externalReadableRoot {
		t.Fatalf("readable=%v err=%v", readable, err)
	}
	rendered, err := Render(baseConfig(), Policy{Writable: writable, Readable: readable})
	if err != nil {
		t.Fatal(err)
	}
	text := string(rendered)
	if !strings.Contains(text, `"`+f.writableRoot+`" = true`) ||
		!strings.Contains(text, `"`+f.externalReadableRoot+`" = "read"`) {
		t.Fatalf("rendered=%q", rendered)
	}
	if strings.Index(text, f.writableRoot) > strings.Index(text, "[permissions.persona-standard.filesystem]") ||
		strings.Index(text, f.externalReadableRoot) < strings.Index(text, "[permissions.persona-standard.filesystem]") {
		t.Fatal("roots rendered into wrong permission sections")
	}
	for _, retained := range []string{
		"[marketplaces.openai-primary-runtime]",
		"source = \"/Users/example/runtime\"",
		"[plugins.\"pdf@openai-primary-runtime\"]",
		"[plugins.\"presentations@openai-primary-runtime\"]",
	} {
		if !strings.Contains(text, retained) {
			t.Fatalf("owner-policy render removed release-scoped plugin state: %s", retained)
		}
	}
}

func TestReadablePolicyAcceptsReviewedExternalDirectoryButRejectsUnsafeRoots(t *testing.T) {
	f := fixture(t)
	link := filepath.Join(filepath.Dir(f.home), "external-link")
	if err := os.Symlink(f.externalReadableRoot, link); err != nil {
		t.Fatal(err)
	}
	if roots, err := ParseReadable(
		[]byte(f.externalReadableRoot+"\n"), f.home, f.policyRoot,
	); err != nil || len(roots) != 1 || roots[0] != f.externalReadableRoot {
		t.Fatalf("external readable root rejected: roots=%v err=%v", roots, err)
	}
	for name, raw := range map[string]string{
		"filesystem root": "/",
		"home":            f.home,
		"policy":          f.policyRoot,
		"policy ancestor": filepath.Dir(f.policyRoot),
		"relative":        "System/Library/Fonts",
		"symlink":         link,
		"missing":         filepath.Join(filepath.Dir(f.home), "missing-system-root"),
		"duplicate":       f.externalReadableRoot + "\n" + f.externalReadableRoot,
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := ParseReadable([]byte(raw+"\n"), f.home, f.policyRoot); err == nil {
				t.Fatal("unsafe readable policy accepted")
			}
		})
	}
}

func TestPolicyRejectsBroadSensitiveSymlinkDuplicateAndMissingRoots(t *testing.T) {
	f := fixture(t)
	link := filepath.Join(f.home, "link")
	if err := os.Symlink(f.writableRoot, link); err != nil {
		t.Fatal(err)
	}
	tests := map[string]string{
		"home":          f.home,
		"policy":        f.policyRoot,
		"policy parent": filepath.Dir(f.policyRoot),
		"outside":       "/private/tmp",
		"relative":      "Desktop/ClawSpace",
		"symlink":       link,
		"missing":       filepath.Join(f.home, "missing"),
		"duplicate":     f.writableRoot + "\n" + f.writableRoot,
	}
	for name, raw := range tests {
		t.Run(name, func(t *testing.T) {
			if _, err := Parse([]byte(raw+"\n"), f.home, f.policyRoot); err == nil {
				t.Fatal("unsafe policy accepted")
			}
		})
	}
}

func TestPolicyTreatsOpenClawAsAnOrdinaryExistingDirectory(t *testing.T) {
	f := fixture(t)
	root := filepath.Join(f.home, "."+"openclaw")
	if err := os.MkdirAll(root, 0700); err != nil {
		t.Fatal(err)
	}
	for name, parseRoot := range map[string]func([]byte, string, string) ([]string, error){
		"writable": Parse,
		"readable": ParseReadable,
	} {
		t.Run(name, func(t *testing.T) {
			roots, err := parseRoot([]byte(root+"\n"), f.home, f.policyRoot)
			if err != nil || !reflect.DeepEqual(roots, []string{root}) {
				t.Fatalf("roots=%v err=%v", roots, err)
			}
		})
	}
}

func TestPolicyRejectsExactReadableWritableOverlap(t *testing.T) {
	f := fixture(t)
	for path, raw := range map[string]string{
		f.writableDraft: f.writableRoot + "\n",
		f.readableDraft: f.writableRoot + "\n",
	} {
		if err := os.WriteFile(path, []byte(raw), 0600); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := LoadPolicy(f.writableDraft, f.readableDraft, f.home, f.policyRoot); err == nil {
		t.Fatal("same root accepted as both readable and writable")
	}
}

func TestApplyCopiesOnlyValidatedPrivateDrafts(t *testing.T) {
	f := fixture(t)
	for path, raw := range map[string]string{
		f.writableDraft:   f.writableRoot + "\n",
		f.readableDraft:   f.readableRoot + "\n",
		f.writableApplied: "",
		f.readableApplied: "",
	} {
		if err := os.WriteFile(path, []byte(raw), 0600); err != nil {
			t.Fatal(err)
		}
	}
	if err := Apply(
		f.writableDraft, f.writableApplied, f.readableDraft, f.readableApplied, f.home, f.policyRoot,
	); err != nil {
		t.Fatal(err)
	}
	for path, want := range map[string]string{
		f.writableApplied: f.writableRoot + "\n",
		f.readableApplied: f.readableRoot + "\n",
	} {
		got, err := os.ReadFile(path)
		if err != nil || string(got) != want {
			t.Fatalf("path=%s applied=%q err=%v", path, got, err)
		}
	}
	if err := os.Chmod(f.readableDraft, 0644); err != nil {
		t.Fatal(err)
	}
	if err := Apply(
		f.writableDraft, f.writableApplied, f.readableDraft, f.readableApplied, f.home, f.policyRoot,
	); err == nil {
		t.Fatal("broad readable draft accepted")
	}
}

func TestDiffReportsAccessAndSortedChanges(t *testing.T) {
	f := fixture(t)
	for path, raw := range map[string]string{
		f.writableDraft:   f.alternateRoot + "\n",
		f.writableApplied: f.writableRoot + "\n",
		f.readableDraft:   f.readableRoot + "\n",
		f.readableApplied: "",
	} {
		if err := os.WriteFile(path, []byte(raw), 0600); err != nil {
			t.Fatal(err)
		}
	}
	got, err := Diff(
		f.writableDraft, f.writableApplied, f.readableDraft, f.readableApplied, f.home, f.policyRoot,
	)
	if err != nil {
		t.Fatal(err)
	}
	want := []Change{
		{Path: f.readableRoot, Access: "read", Added: true},
		{Path: f.writableRoot, Access: "write"},
		{Path: f.alternateRoot, Access: "write", Added: true},
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("diff mismatch: got %#v want %#v", got, want)
	}
}

func TestDiffAndApplyCanRevokeMissingAppliedRoots(t *testing.T) {
	f := fixture(t)
	for path, raw := range map[string]string{
		f.writableDraft:   "",
		f.writableApplied: f.writableRoot + "\n",
		f.readableDraft:   "",
		f.readableApplied: f.readableRoot + "\n",
	} {
		if err := os.WriteFile(path, []byte(raw), 0600); err != nil {
			t.Fatal(err)
		}
	}
	for _, root := range []string{f.writableRoot, f.readableRoot} {
		if err := os.RemoveAll(root); err != nil {
			t.Fatal(err)
		}
	}

	got, err := Diff(
		f.writableDraft, f.writableApplied, f.readableDraft, f.readableApplied,
		f.home, f.policyRoot,
	)
	if err != nil {
		t.Fatal(err)
	}
	want := []Change{
		{Path: f.readableRoot, Access: "read"},
		{Path: f.writableRoot, Access: "write"},
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("diff mismatch: got %#v want %#v", got, want)
	}
	if err := Apply(
		f.writableDraft, f.writableApplied, f.readableDraft, f.readableApplied,
		f.home, f.policyRoot,
	); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{f.writableApplied, f.readableApplied} {
		raw, err := os.ReadFile(path)
		if err != nil || len(raw) != 0 {
			t.Fatalf("path=%s raw=%q err=%v", path, raw, err)
		}
	}
}

func TestDiffStillRejectsMissingDraftAddition(t *testing.T) {
	f := fixture(t)
	missing := filepath.Join(f.home, "missing-new-root")
	for path, raw := range map[string]string{
		f.writableDraft:   missing + "\n",
		f.writableApplied: "",
		f.readableDraft:   "",
		f.readableApplied: "",
	} {
		if err := os.WriteFile(path, []byte(raw), 0600); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := Diff(
		f.writableDraft, f.writableApplied, f.readableDraft, f.readableApplied,
		f.home, f.policyRoot,
	); err == nil {
		t.Fatal("missing draft addition accepted")
	}
}

func TestRenderRejectsMissingOrDuplicateMarkers(t *testing.T) {
	validWritable := WritableBeginMarker + "\n" + WritableEndMarker + "\n"
	validReadable := ReadableBeginMarker + "\n" + ReadableEndMarker + "\n"
	for _, raw := range []string{
		"",
		validWritable,
		validReadable,
		WritableBeginMarker + "\n" + WritableBeginMarker + "\n" + WritableEndMarker + "\n" + validReadable,
		WritableEndMarker + "\n" + WritableBeginMarker + "\n" + validReadable,
		validWritable + ReadableBeginMarker + "\n" + ReadableBeginMarker + "\n" + ReadableEndMarker + "\n",
	} {
		if _, err := Render([]byte(raw), Policy{}); err == nil {
			t.Fatal("invalid markers accepted")
		}
	}
}
