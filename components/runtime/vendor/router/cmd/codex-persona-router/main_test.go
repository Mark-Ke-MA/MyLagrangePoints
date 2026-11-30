package main

import (
	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/store"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

type drainLifetimeCodexFake struct {
	ctx    context.Context
	closed bool
}

func (c *drainLifetimeCodexFake) Turn(context.Context, string, string, string, []byte, []string, func(string) error) (string, []byte, error) {
	return "", nil, nil
}
func (c *drainLifetimeCodexFake) Probe(context.Context) error { return c.ctx.Err() }
func (c *drainLifetimeCodexFake) ReadThread(context.Context, string) (codexapp.ThreadSummary, error) {
	return codexapp.ThreadSummary{}, nil
}
func (c *drainLifetimeCodexFake) ArchivedContains(context.Context, string) (bool, error) {
	return false, nil
}
func (c *drainLifetimeCodexFake) SetThreadName(context.Context, string, string) error {
	return nil
}
func (c *drainLifetimeCodexFake) UnarchiveThread(context.Context, string) error  { return nil }
func (c *drainLifetimeCodexFake) ArchiveThread(context.Context, string) error    { return nil }
func (c *drainLifetimeCodexFake) ResumeThreadIdle(context.Context, string) error { return nil }
func (c *drainLifetimeCodexFake) Close()                                         { c.closed = true }

func TestDrainLifetimeCodexIgnoresOuterCancellationUntilExplicitStop(t *testing.T) {
	outer, cancelOuter := context.WithCancel(context.Background())
	var fake *drainLifetimeCodexFake
	client, stop, err := openDrainLifetimeCodex(outer, func(clientCtx context.Context) (drainLifetimeCodex, error) {
		fake = &drainLifetimeCodexFake{ctx: clientCtx}
		return fake, nil
	})
	if err != nil || client == nil || stop == nil {
		t.Fatal("drain-lifetime client did not initialize")
	}
	cancelOuter()
	select {
	case <-fake.ctx.Done():
		t.Fatal("outer signal cancelled Codex before drain completed")
	default:
	}
	if err := client.Probe(context.Background()); err != nil {
		t.Fatal("Codex lifecycle did not survive outer cancellation")
	}
	stop()
	select {
	case <-fake.ctx.Done():
	default:
		t.Fatal("explicit drain stop did not cancel Codex lifecycle")
	}
	if !fake.closed {
		t.Fatal("explicit drain stop did not close Codex client")
	}
	stop()
}

func TestPlatformInteractionTimingPolicy(t *testing.T) {
	if platformTurnTimeout != 20*time.Minute {
		t.Fatalf("platform turn timeout = %s, want 20m", platformTurnTimeout)
	}
	if platformActivityLifetime != 21*time.Minute {
		t.Fatalf("platform activity lifetime = %s, want 21m", platformActivityLifetime)
	}
}

func TestValidateConfigFailClosed(t *testing.T) {
	root := t.TempDir()
	if err := os.Chmod(root, 0700); err != nil {
		t.Fatal(err)
	}
	state := filepath.Join(root, "state")
	home := filepath.Join(root, "home")
	codexSpace := filepath.Join(root, "CodexSpace")
	workspace := filepath.Join(codexSpace, "Private_Test")
	publicInbox := filepath.Join(codexSpace, "Public_Inbox")
	publicTools := filepath.Join(codexSpace, "Public_Tools")
	media := filepath.Join(state, "media")
	for _, p := range []string{state, home, workspace, publicInbox, publicTools, media} {
		if err := os.MkdirAll(p, 0700); err != nil {
			t.Fatal(err)
		}
	}
	key := filepath.Join(root, "key")
	if err := os.WriteFile(key, make([]byte, 32), 0600); err != nil {
		t.Fatal(err)
	}
	cfg := config{Persona: "p", ProtectedMainTitle: "主会话 - 测试", StateDir: state, Database: filepath.Join(state, "router.db"), DigestKeyFile: key, CodexHome: home, Workspace: workspace, PermissionProfile: "persona-standard", MainApprovalPolicy: "on-request", PlatformApproval: "never", RuntimeRoots: []string{workspace, publicInbox, publicTools}, DefaultMainModel: "gpt-5.6-terra", DefaultMainEffort: "low", DefaultMainTier: "default", HealthSocket: filepath.Join(state, "health.sock"), HistorySocket: filepath.Join(root, ".codex-router", "interfaces", "main-history", "p", "history.sock"), MediaDir: media}
	raw, _ := json.Marshal(cfg)
	path := filepath.Join(root, "config.json")
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := validate(path); err != nil {
		t.Fatal(err)
	}
	cfg.ProtectedMainTitle = ""
	raw, _ = json.Marshal(cfg)
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := validate(path); err == nil {
		t.Fatal("missing protected main title accepted")
	}
	cfg.ProtectedMainTitle = "主会话 - 测试"
	cfg.MainApprovalPolicy = "never"
	raw, _ = json.Marshal(cfg)
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := validate(path); err == nil {
		t.Fatal("non-interactive main approval accepted")
	}
	cfg.MainApprovalPolicy = "on-request"
	cfg.PlatformApproval = "on-request"
	raw, _ = json.Marshal(cfg)
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := validate(path); err == nil {
		t.Fatal("interactive platform approval accepted")
	}
	cfg.PlatformApproval = "never"
	cfg.DefaultMainEffort = "invalid"
	raw, _ = json.Marshal(cfg)
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := validate(path); err == nil {
		t.Fatal("invalid main default profile accepted")
	}
	cfg.DefaultMainEffort = "low"
	raw, _ = json.Marshal(cfg)
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(path, 0644); err != nil {
		t.Fatal(err)
	}
	if err := validate(path); err == nil {
		t.Fatal("unsafe config mode accepted")
	}
	if err := os.Chmod(path, 0600); err != nil {
		t.Fatal(err)
	}
	cfg.Database = filepath.Join(root, "escape.db")
	raw, _ = json.Marshal(cfg)
	if err := os.WriteFile(path, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := validate(path); err == nil {
		t.Fatal("escaped database accepted")
	}
}

func TestPlatformModeRequiresExplicitConsistentShape(t *testing.T) {
	if !validPlatformMode("", "", "") {
		t.Fatal("legacy config was not retained")
	}
	if !validPlatformMode("gui-only", "", "") ||
		validPlatformMode("gui-only", "/private/telegram", "") {
		t.Fatal("GUI-only platform shape rejected or widened")
	}
	if !validPlatformMode("bridged", "/private/telegram", "") ||
		validPlatformMode("bridged", "", "") ||
		validPlatformMode("unknown", "", "") {
		t.Fatal("bridged or unknown platform mode accepted incorrectly")
	}
}

func TestGUIOnlyRuntimeMayAssembleWithoutPlatformAdapter(t *testing.T) {
	if !platformAssemblyAllowed("gui-only", 0) ||
		platformAssemblyAllowed("", 0) ||
		platformAssemblyAllowed("bridged", 0) ||
		!platformAssemblyAllowed("bridged", 1) {
		t.Fatal("runtime platform assembly mode drift")
	}
}

func TestValidateConfigRejectsBroadCodexHomeAndEscapedMedia(t *testing.T) {
	root := t.TempDir()
	state := filepath.Join(root, "state")
	home := filepath.Join(root, "home")
	codexSpace := filepath.Join(root, "CodexSpace")
	workspace := filepath.Join(codexSpace, "Private_Test")
	publicInbox := filepath.Join(codexSpace, "Public_Inbox")
	publicTools := filepath.Join(codexSpace, "Public_Tools")
	media := filepath.Join(state, "media")
	for _, p := range []string{state, home, workspace, publicInbox, publicTools, media} {
		if err := os.MkdirAll(p, 0700); err != nil {
			t.Fatal(err)
		}
	}
	key := filepath.Join(root, "key")
	if err := os.WriteFile(key, make([]byte, 32), 0600); err != nil {
		t.Fatal(err)
	}
	cfg := config{Persona: "p", ProtectedMainTitle: "主会话 - 测试", StateDir: state, Database: filepath.Join(state, "router.db"), DigestKeyFile: key, CodexHome: home, Workspace: workspace, PermissionProfile: "persona-standard", MainApprovalPolicy: "on-request", PlatformApproval: "never", RuntimeRoots: []string{workspace, publicInbox, publicTools}, DefaultMainModel: "gpt-5.6-terra", DefaultMainEffort: "low", DefaultMainTier: "default", HealthSocket: filepath.Join(state, "health.sock"), HistorySocket: filepath.Join(root, ".codex-router", "interfaces", "main-history", "p", "history.sock"), MediaDir: media}
	path := filepath.Join(root, "config.json")
	write := func() {
		raw, _ := json.Marshal(cfg)
		if err := os.WriteFile(path, raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	write()
	for _, mode := range []os.FileMode{0755, 0770} {
		if err := os.Chmod(home, mode); err != nil {
			t.Fatal(err)
		}
		if err := validate(path); err == nil {
			t.Fatalf("Codex home mode %04o accepted", mode)
		}
	}
	if err := os.Chmod(home, 0700); err != nil {
		t.Fatal(err)
	}
	escapedMedia := filepath.Join(root, "escaped-media")
	if err := os.Mkdir(escapedMedia, 0700); err != nil {
		t.Fatal(err)
	}
	cfg.MediaDir = escapedMedia
	write()
	if err := validate(path); err == nil {
		t.Fatal("media directory outside state accepted")
	}
	cfg.MediaDir = media
	realParent := filepath.Join(root, "real-parent")
	realHome := filepath.Join(realParent, "home")
	if err := os.MkdirAll(realHome, 0700); err != nil {
		t.Fatal(err)
	}
	linkParent := filepath.Join(root, "linked-parent")
	if err := os.Symlink(realParent, linkParent); err != nil {
		t.Fatal(err)
	}
	cfg.CodexHome = filepath.Join(linkParent, "home")
	write()
	if err := validate(path); err == nil {
		t.Fatal("Codex home below symlink ancestor accepted")
	}
}

func TestRuntimeRootsRestrictedToPersonaAndApprovedPublicRoots(t *testing.T) {
	base := t.TempDir()
	codexSpace := filepath.Join(base, "CodexSpace")
	own := filepath.Join(codexSpace, "Private_Own")
	sibling := filepath.Join(codexSpace, "Private_Sibling")
	siblingChild := filepath.Join(sibling, "subdir")
	publicInbox := filepath.Join(codexSpace, "Public_Inbox")
	publicTools := filepath.Join(codexSpace, "Public_Tools")
	publicToolsChild := filepath.Join(publicTools, "ArXiv2md")
	for _, path := range []string{own, siblingChild, publicInbox, publicToolsChild} {
		if err := os.MkdirAll(path, 0700); err != nil {
			t.Fatal(err)
		}
	}
	if err := validateRuntimeRoots(own, []string{codexSpace}); err == nil {
		t.Fatal("CodexSpace top-level write root accepted")
	}
	if err := validateRuntimeRoots(own, []string{own}); err == nil {
		t.Fatal("missing public roots accepted")
	}
	if err := validateRuntimeRoots(own, []string{own, publicInbox, publicTools, sibling}); err == nil {
		t.Fatal("persona sibling write root accepted")
	}
	if err := validateRuntimeRoots(own, []string{own, publicInbox, siblingChild}); err == nil {
		t.Fatal("persona sibling descendant write root accepted")
	}
	if err := validateRuntimeRoots(own, []string{base, publicInbox, publicTools}); err == nil {
		t.Fatal("CodexSpace parent write root accepted")
	}
	if err := validateRuntimeRoots(own, []string{own, publicInbox, publicTools}); err != nil {
		t.Fatalf("standard roots rejected: %v", err)
	}
	if err := validateRuntimeRoots(own, []string{own, publicInbox, publicToolsChild}); err == nil {
		t.Fatal("partial Public_Tools root accepted")
	}
	unapproved := filepath.Join(codexSpace, "Public_Other")
	if err := os.Mkdir(unapproved, 0700); err != nil {
		t.Fatal(err)
	}
	if err := validateRuntimeRoots(own, []string{own, publicInbox, unapproved}); err == nil {
		t.Fatal("unapproved public sibling accepted")
	}
	rel, _ := filepath.Rel(own, sibling)
	if rel != ".."+string(filepath.Separator)+"Private_Sibling" {
		t.Fatal("test setup did not prove sibling escape")
	}
}

func TestServePairingMustMatchDurableBootstrap(t *testing.T) {
	state := filepath.Join(t.TempDir(), "state")
	if err := os.Mkdir(state, 0700); err != nil {
		t.Fatal(err)
	}
	st, err := store.Open(filepath.Join(state, "router.db"), "p", make([]byte, 32))
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()
	if err := st.Bootstrap("thread", []store.OwnerBinding{{Platform: "telegram", Account: "a", Owner: "owner"}}, []store.EndpointBinding{{Platform: "telegram", Account: "a", Conversation: "chat"}}); err != nil {
		t.Fatal(err)
	}
	if err := verifyRuntimeBinding(st, "telegram", "a", "owner", "chat", ""); err != nil {
		t.Fatal(err)
	}
	for _, values := range [][4]string{
		{"other", "owner", "chat", ""},
		{"a", "other", "chat", ""},
		{"a", "owner", "other", ""},
	} {
		if err := verifyRuntimeBinding(st, "telegram", values[0], values[1], values[2], values[3]); err == nil {
			t.Fatal("drifted private platform config accepted")
		}
	}
}
func TestCandidateGateRequiresMarkerAndExplicitFlag(t *testing.T) {
	root := t.TempDir()
	marker := filepath.Join(root, "CANDIDATE_NOT_DEPLOYABLE")
	if err := os.WriteFile(marker, []byte("This marker blocks LaunchAgent preflight until live gates pass."), 0644); err != nil {
		t.Fatal(err)
	}
	if err := requireCandidateGate(marker, false); err == nil {
		t.Fatal("implicit gate accepted")
	}
	if err := requireCandidateGate(marker, true); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(root, "link")
	if err := os.Symlink(marker, link); err != nil {
		t.Fatal(err)
	}
	if err := requireCandidateGate(link, true); err == nil {
		t.Fatal("marker symlink accepted")
	}
}

func TestCandidateAndReleaseModesAreMutuallyExclusive(t *testing.T) {
	if err := authorizeMode("", false, "", "serve", "/private/config"); err == nil {
		t.Fatal("missing execution mode accepted")
	}
	if err := authorizeMode("/candidate", true, "/release", "serve", "/private/config"); err == nil {
		t.Fatal("candidate and release modes combined")
	}
	if err := authorizeMode("", false, "/missing-release", "bootstrap", "/private/config"); err == nil {
		t.Fatal("release bootstrap accepted")
	}
}

func TestActionInputsAreExactAndReconcileRequiresProtectedFileArgument(t *testing.T) {
	if err := validateActionInputs("serve", "", "", ""); err != nil {
		t.Fatal(err)
	}
	if err := validateActionInputs("bootstrap", "/private/thread", "/private/bindings", ""); err != nil {
		t.Fatal(err)
	}
	if err := validateActionInputs("reconcile", "", "", "/private/reconcile"); err != nil {
		t.Fatal(err)
	}
	for _, values := range [][4]string{
		{"serve", "", "", "/private/reconcile"},
		{"reconcile", "", "", ""},
		{"reconcile", "/private/thread", "", "/private/reconcile"},
		{"reconcile", "", "/private/bindings", "/private/reconcile"},
		{"bootstrap", "", "/private/bindings", ""},
		{"bootstrap", "/private/thread", "", ""},
		{"other", "", "", ""},
	} {
		if err := validateActionInputs(values[0], values[1], values[2], values[3]); err == nil {
			t.Fatal("inexact action inputs accepted")
		}
	}
}

func TestFeishuActivityEmojiIsExplicitAndConstrained(t *testing.T) {
	for _, value := range []string{"SYNTHETIC", "PROCESSING_1", "Typing", "OnIt", "OneSecond"} {
		if !safeEmojiType(value) {
			t.Fatalf("safe emoji type rejected: %s", value)
		}
	}
	for _, value := range []string{"", "HAS-HYPHEN", "HAS SPACE", "表情", strings.Repeat("A", 65)} {
		if safeEmojiType(value) {
			t.Fatal("unsafe emoji type accepted")
		}
	}
}
