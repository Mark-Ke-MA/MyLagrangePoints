package main

import (
	"codex-persona-router/internal/maincontrol"
	"codex-persona-router/internal/securefs"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func TestControlMessageNeverReportsAbortedCleanupAsCommitted(t *testing.T) {
	if message, accepted := controlMessage(maincontrol.RotationResult{CleanupIncomplete: true}, errors.New("aborted")); accepted || message != "" {
		t.Fatalf("aborted cleanup was accepted as %q", message)
	}
	message, accepted := controlMessage(maincontrol.RotationResult{Committed: true, CleanupIncomplete: true}, nil)
	if !accepted || message != "main control rotation applied; cleanup incomplete" {
		t.Fatalf("committed cleanup was misclassified: accepted=%t message=%q", accepted, message)
	}
	message, accepted = controlMessage(maincontrol.RotationResult{RolledBack: true, CleanupIncomplete: true}, errors.New("cleanup"))
	if !accepted || message != "main control rollback applied; cleanup incomplete" {
		t.Fatalf("rollback cleanup was misclassified: accepted=%t message=%q", accepted, message)
	}
}

func TestCandidateControlGateAndProductionConfigIsolation(t *testing.T) {
	root := t.TempDir()
	if err := os.Chmod(root, 0700); err != nil {
		t.Fatal(err)
	}
	marker := filepath.Join(root, "CANDIDATE_NOT_DEPLOYABLE")
	if err := os.WriteFile(marker, []byte("This marker blocks LaunchAgent preflight until live gates pass."), 0644); err != nil {
		t.Fatal(err)
	}
	if _, err := authorize(marker, false, "", "/private/config"); err == nil {
		t.Fatal("implicit candidate control accepted")
	}
	got, err := authorize(marker, true, "", "/private/config")
	if err != nil || got != "/private/config" {
		t.Fatal("explicit candidate gate rejected")
	}
	if _, err := authorize(marker, true, "/private/operator-approval", "/private/config"); err == nil {
		t.Fatal("candidate and production capabilities combined")
	}
	if _, err := authorize("", false, "/private/missing", "/private/injected"); err == nil {
		t.Fatal("production accepted caller-injected runtime config")
	}
}

func TestOperationIDIsBoundedAndContentFree(t *testing.T) {
	for _, good := range []string{"rotation-1", "retry_same_operation", "A1"} {
		if !validOperationID(good) {
			t.Fatalf("valid operation rejected: %q", good)
		}
	}
	for _, bad := range []string{"", "../escape", "contains space", string(make([]byte, 129))} {
		if validOperationID(bad) {
			t.Fatalf("unsafe operation accepted: %q", bad)
		}
	}
}

func TestControlConfigAcceptsExactRouterShapeAndRejectsUnknownFields(t *testing.T) {
	root := t.TempDir()
	if err := os.Chmod(root, 0700); err != nil {
		t.Fatal(err)
	}
	state := filepath.Join(root, "state")
	home := filepath.Join(root, "home")
	codexSpace := filepath.Join(root, "CodexSpace")
	workspace := filepath.Join(codexSpace, "Private_P")
	publicInbox := filepath.Join(codexSpace, "Public_Inbox")
	publicTools := filepath.Join(codexSpace, "Public_Tools")
	media := filepath.Join(state, "media")
	for _, path := range []string{state, home, workspace, publicInbox, publicTools, media} {
		if err := os.MkdirAll(path, 0700); err != nil {
			t.Fatal(err)
		}
	}
	key := filepath.Join(root, "key")
	if err := os.WriteFile(key, make([]byte, 32), 0600); err != nil {
		t.Fatal(err)
	}
	value := map[string]any{
		"persona": "p", "state_dir": state, "database": filepath.Join(state, "router.db"),
		"protected_main_title": "主会话 - 测试",
		"digest_key_file":      key, "codex_home": home, "workspace": workspace,
		"permission_profile": "persona-standard", "main_approval_policy": "on-request",
		"platform_approval_policy": "never",
		"runtime_roots":            []string{workspace, publicInbox, publicTools},
		"default_main_model":       "gpt-5.6-terra", "default_main_effort": "low",
		"default_main_service_tier": "default",
		"health_socket":             filepath.Join(state, "health.sock"),
		"main_history_socket":       filepath.Join(root, ".codex-router", "interfaces", "main-history", "p", "history.sock"),
		"media_dir":                 media,
		"platform_mode":             "bridged",
		"telegram_config_file":      filepath.Join(root, "telegram.json"),
		"feishu_config_file":        filepath.Join(root, "feishu.json"),
		"ingress_digest_key_file":   filepath.Join(root, "ingress.key"),
	}
	path := filepath.Join(root, "config.json")
	write := func() {
		raw, _ := json.Marshal(value)
		if err := os.WriteFile(path, raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	write()
	raw, _ := os.ReadFile(path)
	var decoded config
	if err := strictDecode(raw, &decoded); err != nil {
		t.Fatalf("fixture did not match router config shape: %v", err)
	}
	if err := securefs.CheckPrivateFile(key, false); err != nil {
		t.Fatalf("fixture key was not private: %v", err)
	}
	if _, err := loadConfig(path); err != nil {
		t.Fatal(err)
	}
	delete(value, "protected_main_title")
	write()
	if _, err := loadConfig(path); err == nil {
		t.Fatal("missing protected main title accepted")
	}
	value["protected_main_title"] = "主会话 - 测试"
	value["runtime_roots"] = []string{workspace}
	write()
	if _, err := loadConfig(path); err == nil {
		t.Fatal("incomplete standard runtime roots accepted")
	}
	value["runtime_roots"] = []string{workspace, publicInbox, publicTools}
	value["default_main_effort"] = "invalid"
	write()
	if _, err := loadConfig(path); err == nil {
		t.Fatal("invalid main default profile accepted")
	}
	value["default_main_effort"] = "low"
	value["unexpected"] = true
	write()
	if _, err := loadConfig(path); err == nil {
		t.Fatal("unknown router config field accepted")
	}
}

func TestControlPlatformModeRejectsAccidentalAdapterOmission(t *testing.T) {
	if !validControlPlatformMode("gui-only", "", "") ||
		validControlPlatformMode("gui-only", "/private/telegram", "") ||
		!validControlPlatformMode("bridged", "", "/private/feishu") ||
		validControlPlatformMode("bridged", "", "") ||
		validControlPlatformMode("unknown", "", "") {
		t.Fatal("control platform mode validation drift")
	}
}

func TestOperatorCommandNeverCreatesMissingRuntimeLock(t *testing.T) {
	state := filepath.Join(t.TempDir(), "state")
	if err := os.Mkdir(state, 0700); err != nil {
		t.Fatal(err)
	}
	lockPath := filepath.Join(state, "router.lock")
	if _, err := acquireOperatorLock(state, false); err == nil {
		t.Fatal("operator command accepted missing runtime lock")
	}
	if _, err := os.Lstat(lockPath); !os.IsNotExist(err) {
		t.Fatal("operator command created or changed missing runtime lock")
	}
}

func TestInitializerMayCreateFreshRuntimeLockButRotationMayNot(t *testing.T) {
	state := filepath.Join(t.TempDir(), "state")
	if err := os.Mkdir(state, 0700); err != nil {
		t.Fatal(err)
	}
	lock, err := acquireOperatorLock(state, true)
	if err != nil {
		t.Fatal("initializer could not establish first runtime lock")
	}
	lock.Close()
	if _, err := os.Lstat(filepath.Join(state, "router.lock")); err != nil {
		t.Fatal("initializer did not leave the runtime singleton anchor")
	}
}
