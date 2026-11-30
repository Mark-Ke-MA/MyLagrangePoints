package launcher

import (
	"bufio"
	"bytes"
	"codex-persona-router/internal/toolchain"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

func canonicalUnixHome(t *testing.T) string {
	t.Helper()
	home, err := os.UserHomeDir()
	if err != nil {
		t.Fatal(err)
	}
	canonical, err := filepath.EvalSymlinks(home)
	if err != nil {
		t.Fatal(err)
	}
	return canonical
}

func testRuntimePolicy() []byte {
	return []byte("default_permissions = \"persona-standard\"\n" +
		"[features.network_proxy]\nenabled = true\ndomains = {}\n" +
		"[permissions.persona-standard]\nextends = \":workspace\"\n" +
		"[permissions.persona-standard.workspace_roots]\n\"/tmp/workspace\" = true\n" +
		"[permissions.persona-standard.filesystem]\n\":root\" = \"deny\"\n\":minimal\" = \"read\"\n" +
		"[permissions.persona-standard.network]\nenabled = false\n" +
		"[permissions.persona-networked]\nextends = \"persona-standard\"\n" +
		"[permissions.persona-networked.network]\nenabled = true\nallow_local_binding = false\n" +
		"[permissions.persona-networked.network.domains]\n\"*\" = \"allow\"\n" +
		"[projects.\"/tmp/workspace\"]\ntrust_level = \"trusted\"\n")
}

func TestLauncherPlanIsFixedAndShellFree(t *testing.T) {
	root := t.TempDir()
	home, workspace := filepath.Join(root, "home"), filepath.Join(root, "workspace")
	controlDir := filepath.Join(home, "app-server-control")
	for _, dir := range []string{home, workspace, controlDir} {
		if err := os.MkdirAll(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	binary := filepath.Join(root, "codex-1.2.3")
	if err := os.WriteFile(binary, []byte("synthetic"), 0500); err != nil {
		t.Fatal(err)
	}
	configDir := filepath.Join(root, "config-source")
	if err := os.Mkdir(configDir, 0700); err != nil {
		t.Fatal(err)
	}
	codexConfig := filepath.Join(configDir, "codex-config.toml")
	if err := os.WriteFile(codexConfig, []byte("default_permissions = \"persona-standard\"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	socket := filepath.Join(controlDir, "app-server-control.sock")
	unixHome := canonicalUnixHome(t)
	runtimePolicy := filepath.Join(configDir, "runtime-policy.toml")
	if err := os.WriteFile(runtimePolicy, testRuntimePolicy(), 0600); err != nil {
		t.Fatal(err)
	}
	plan, err := Validate(Config{
		CodexBinary: binary, UnixHome: unixHome, CodexHome: home, Workspace: workspace,
		ControlSocket: socket, UserConfigSeed: codexConfig, RuntimePolicy: runtimePolicy,
	})
	if err != nil {
		t.Fatal(err)
	}
	want := []string{binary, "app-server"}
	overrides, err := ParseRuntimeOverrides(testRuntimePolicy())
	if err != nil {
		t.Fatal(err)
	}
	for _, override := range overrides {
		want = append(want, "-c", override)
	}
	want = append(want, "--remote-control", "--listen", "unix://"+socket)
	if !reflect.DeepEqual(plan.Args, want) || plan.Workspace != workspace {
		t.Fatalf("unexpected exec plan: %#v", plan)
	}
	for _, value := range plan.Env {
		if value == "" {
			t.Fatal("empty environment entry")
		}
	}
	if !reflect.DeepEqual(plan.Env, toolchain.Environment(unixHome, home)) {
		t.Fatalf("launcher environment confuses Unix HOME and CODEX_HOME: %#v", plan.Env)
	}
}

func TestLauncherRejectsSymlinkBroadBinaryAndSocketEscape(t *testing.T) {
	root := t.TempDir()
	home, workspace := filepath.Join(root, "home"), filepath.Join(root, "workspace")
	controlDir := filepath.Join(home, "app-server-control")
	for _, dir := range []string{home, workspace, controlDir} {
		if err := os.MkdirAll(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	binary := filepath.Join(root, "codex")
	if err := os.WriteFile(binary, nil, 0722); err != nil {
		t.Fatal(err)
	}
	configDir := filepath.Join(root, "config-source")
	if err := os.Mkdir(configDir, 0700); err != nil {
		t.Fatal(err)
	}
	codexConfig := filepath.Join(configDir, "codex-config.toml")
	if err := os.WriteFile(codexConfig, []byte("config"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(binary, 0722); err != nil {
		t.Fatal(err)
	}
	runtimePolicy := filepath.Join(configDir, "runtime-policy.toml")
	if err := os.WriteFile(runtimePolicy, testRuntimePolicy(), 0600); err != nil {
		t.Fatal(err)
	}
	cfg := Config{
		CodexBinary: binary, UnixHome: canonicalUnixHome(t), CodexHome: home,
		Workspace: workspace, ControlSocket: filepath.Join(controlDir, "app-server-control.sock"),
		UserConfigSeed: codexConfig, RuntimePolicy: runtimePolicy,
	}
	if _, err := Validate(cfg); err == nil {
		t.Fatal("group/world-writable binary accepted")
	}
	if err := os.Chmod(binary, 0500); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(root, "codex-link")
	if err := os.Symlink(binary, link); err != nil {
		t.Fatal(err)
	}
	cfg.CodexBinary = link
	if _, err := Validate(cfg); err == nil {
		t.Fatal("symlink binary accepted")
	}
	cfg.CodexBinary = binary
	cfg.ControlSocket = filepath.Join(root, "escaped.sock")
	if _, err := Validate(cfg); err == nil {
		t.Fatal("control socket escape accepted")
	}
}

func TestLauncherRejectsWrongUnixHomeAndBroadPrivateDirectories(t *testing.T) {
	root := t.TempDir()
	home, workspace := filepath.Join(root, "home"), filepath.Join(root, "workspace")
	controlDir := filepath.Join(home, "app-server-control")
	for _, dir := range []string{home, workspace, controlDir} {
		if err := os.MkdirAll(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	binary := filepath.Join(root, "codex")
	if err := os.WriteFile(binary, nil, 0500); err != nil {
		t.Fatal(err)
	}
	configDir := filepath.Join(root, "config-source")
	if err := os.Mkdir(configDir, 0700); err != nil {
		t.Fatal(err)
	}
	codexConfig := filepath.Join(configDir, "codex-config.toml")
	if err := os.WriteFile(codexConfig, []byte("config"), 0600); err != nil {
		t.Fatal(err)
	}
	runtimePolicy := filepath.Join(configDir, "runtime-policy.toml")
	if err := os.WriteFile(runtimePolicy, testRuntimePolicy(), 0600); err != nil {
		t.Fatal(err)
	}
	cfg := Config{
		CodexBinary: binary, UnixHome: canonicalUnixHome(t), CodexHome: home,
		Workspace: workspace, ControlSocket: filepath.Join(controlDir, "app-server-control.sock"),
		UserConfigSeed: codexConfig, RuntimePolicy: runtimePolicy,
	}
	cfg.UnixHome = root
	if _, err := Validate(cfg); err == nil {
		t.Fatal("operator-selected Unix HOME accepted")
	}
	cfg.UnixHome = canonicalUnixHome(t)
	for _, test := range []struct {
		path string
		mode os.FileMode
	}{
		{home, 0755},
		{home, 0770},
		{controlDir, 0755},
		{controlDir, 0770},
	} {
		if err := os.Chmod(test.path, test.mode); err != nil {
			t.Fatal(err)
		}
		if _, err := Validate(cfg); err == nil {
			t.Fatalf("private directory mode %04o accepted for %s", test.mode, test.path)
		}
		if err := os.Chmod(test.path, 0700); err != nil {
			t.Fatal(err)
		}
	}
}

func TestInstallCodexConfigSeedsOnceAndPreservesUserSettings(t *testing.T) {
	root := t.TempDir()
	home := filepath.Join(root, "home")
	if err := os.Mkdir(home, 0700); err != nil {
		t.Fatal(err)
	}
	sourceDir := filepath.Join(root, "source")
	if err := os.Mkdir(sourceDir, 0700); err != nil {
		t.Fatal(err)
	}
	seedSource := filepath.Join(sourceDir, "user-seed.toml")
	userTarget := filepath.Join(home, "config.toml")
	backupTarget := filepath.Join(root, "backups", "r1.toml")
	seed := []byte("[features]\nmemories = true\n")
	if err := os.WriteFile(seedSource, seed, 0600); err != nil {
		t.Fatal(err)
	}
	plan := Plan{
		UserConfigSeedSource: seedSource, UserConfigTarget: userTarget,
		UserConfigBackupTarget: backupTarget,
	}
	if err := InstallCodexConfig(plan); err != nil {
		t.Fatal(err)
	}
	got, err := os.ReadFile(userTarget)
	if err != nil || !reflect.DeepEqual(got, seed) {
		t.Fatalf("user seed mismatch: err=%v", err)
	}
	info, err := os.Lstat(userTarget)
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm() != 0600 {
		t.Fatal("active config mode drift")
	}
	userEdited := []byte("default_permissions = \"persona-standard\"\n[features]\nmemories = true\n\n[features.network_proxy]\nenabled = true\n\n[permissions.persona-standard.workspace_roots]\n\"/stale\" = true\n\n[memories]\nuse_memories = true\n\n[plugins.\"pdf@example\"]\nenabled = true\n")
	if err := os.WriteFile(userTarget, userEdited, 0600); err != nil {
		t.Fatal(err)
	}
	if err := InstallCodexConfig(plan); err != nil {
		t.Fatal("config update failed")
	}
	got, _ = os.ReadFile(userTarget)
	text := string(got)
	if strings.Contains(text, "default_permissions") || strings.Contains(text, "network_proxy") ||
		strings.Contains(text, "permissions.persona-standard") || !strings.Contains(text, "memories = true") ||
		!strings.Contains(text, "use_memories = true") || !strings.Contains(text, `plugins."pdf@example"`) {
		t.Fatalf("managed-key cleanup damaged user config: %q", text)
	}
	backup, err := os.ReadFile(backupTarget)
	if err != nil || !reflect.DeepEqual(backup, userEdited) {
		t.Fatalf("pre-migration backup mismatch: err=%v", err)
	}
	if err := InstallCodexConfig(plan); err != nil {
		t.Fatal("idempotent reinstall failed with existing backup")
	}
	if err := os.Remove(userTarget); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(seedSource, userTarget); err != nil {
		t.Fatal(err)
	}
	if err := InstallCodexConfig(plan); err == nil {
		t.Fatal("symlink user config target accepted")
	}
}

func TestRuntimeOverridesRenderOwnerPolicyWithoutTouchingUserConfig(t *testing.T) {
	root := t.TempDir()
	unixHome := filepath.Join(root, "home")
	policyRoot := filepath.Join(unixHome, ".codex-owner-policy", "test-beta")
	allowed := filepath.Join(unixHome, "Desktop", "ClawSpace")
	readable := filepath.Join(unixHome, ".codex-homes", "test-beta", "skills", ".system", "openai-docs")
	sourceDir := filepath.Join(root, "source")
	codexHome := filepath.Join(root, "codex-home")
	for _, dir := range []string{policyRoot, allowed, readable, sourceDir, codexHome} {
		if err := os.MkdirAll(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	seedSource := filepath.Join(sourceDir, "user-seed.toml")
	runtimeSource := filepath.Join(sourceDir, "runtime-policy.toml")
	applied := filepath.Join(policyRoot, "applied-roots.txt")
	readableApplied := filepath.Join(policyRoot, "applied-readable-roots.txt")
	userTarget := filepath.Join(codexHome, "config.toml")
	base := string(testRuntimePolicy())
	base = strings.Replace(base, `"/tmp/workspace" = true`, `"/tmp/workspace" = true`+"\n"+
		"# BEGIN OWNER-MANAGED EXTRA WRITABLE ROOTS\n# END OWNER-MANAGED EXTRA WRITABLE ROOTS", 1)
	base = strings.Replace(base, `":minimal" = "read"`, `":minimal" = "read"`+"\n"+
		"# BEGIN OWNER-MANAGED EXTRA READABLE ROOTS\n# END OWNER-MANAGED EXTRA READABLE ROOTS", 1)
	if err := os.WriteFile(seedSource, []byte("[features]\nmemories = true\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(runtimeSource, []byte(base), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(applied, []byte(allowed+"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(readableApplied, []byte(readable+"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	plan := Plan{
		UserConfigSeedSource: seedSource,
		UserConfigTarget:     userTarget,
		RuntimePolicySource:  runtimeSource,
		OwnerPolicy:          applied,
		ReadablePolicy:       readableApplied,
		UnixHome:             unixHome,
		PolicyRoot:           policyRoot,
	}
	if err := InstallCodexConfig(plan); err != nil {
		t.Fatal(err)
	}
	overrides, err := RuntimeOverrides(plan)
	if err != nil {
		t.Fatal(err)
	}
	joined := strings.Join(overrides, "\n")
	if !strings.Contains(joined, `"`+allowed+`"=true`) ||
		!strings.Contains(joined, `"`+readable+`"="read"`) {
		t.Fatalf("rendered runtime overrides=%q", joined)
	}
	user, err := os.ReadFile(userTarget)
	if err != nil || strings.Contains(string(user), allowed) || strings.Contains(string(user), readable) ||
		!strings.Contains(string(user), "memories = true") {
		t.Fatalf("user config was contaminated by owner policy: %q err=%v", user, err)
	}
}

func TestStripManagedConfigPreservesUnrelatedGUISettings(t *testing.T) {
	raw := []byte("# keep\ndefault_permissions = \"persona-standard\"\n" +
		"developer_instructions = \"\"\"\n[permissions.lookalike]\nnetwork_proxy = true\n\"\"\"\n" +
		"[features]\nmemories = true\nnetwork_proxy = { enabled = true }\n" +
		"[permissions.persona-standard]\nextends = \":workspace\"\n" +
		"# removed with managed section\n" +
		"[memories]\ngenerate_memories = true\nuse_memories = true\n" +
		"[plugins.\"pdf@example\"]\nenabled = true\n")
	cleaned, changed, err := StripManagedConfig(raw)
	if err != nil || !changed {
		t.Fatalf("managed config was not stripped: changed=%v err=%v", changed, err)
	}
	text := string(cleaned)
	for _, forbidden := range []string{"default_permissions", "network_proxy = { enabled", "permissions.persona-standard", "removed with managed"} {
		if strings.Contains(text, forbidden) {
			t.Fatalf("managed key survived: %s in %q", forbidden, text)
		}
	}
	for _, retained := range []string{"# keep", "developer_instructions", "[permissions.lookalike]", "memories = true", "generate_memories = true", "use_memories = true", `[plugins."pdf@example"]`} {
		if !strings.Contains(text, retained) {
			t.Fatalf("user setting was removed: %s from %q", retained, text)
		}
	}
	second, changedAgain, err := StripManagedConfig(cleaned)
	if err != nil || changedAgain || !reflect.DeepEqual(second, cleaned) {
		t.Fatal("managed config cleanup is not idempotent")
	}
}

func TestStripManagedConfigRejectsMultilineManagedValues(t *testing.T) {
	for _, raw := range [][]byte{
		[]byte("default_permissions = \"\"\"\npersona-standard\n\"\"\"\n[features]\nmemories = true\n"),
		[]byte("[permissions.persona-standard]\nfilesystem = \"\"\"\nread-only\n\"\"\"\n[features]\nmemories = true\n"),
	} {
		if _, _, err := StripManagedConfig(raw); err == nil {
			t.Fatal("multiline managed value was not rejected")
		}
	}
}

func TestInstalledCodexAcceptsRuntimePolicyOverrides(t *testing.T) {
	binary := os.Getenv("CODEX_INTEGRATION_BIN")
	if binary == "" {
		t.Skip("set CODEX_INTEGRATION_BIN for installed Codex compatibility")
	}
	policy, err := os.ReadFile("../../codex-runtime-policy.example.toml")
	if err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	codexHome := filepath.Join(root, "codex-home")
	policyDir := filepath.Join(root, "policy")
	workspace := filepath.Join(root, "Private_TestBeta_System")
	if err := os.Mkdir(codexHome, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(policyDir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(workspace, 0700); err != nil {
		t.Fatal(err)
	}
	policy = []byte(strings.ReplaceAll(string(policy), "/Users/owner", root))
	policy = []byte(strings.ReplaceAll(string(policy), "<new_persona>", "test-beta"))
	policy = []byte(strings.ReplaceAll(string(policy), "<private_workspace>", "Private_TestBeta_System"))
	policyPath := filepath.Join(policyDir, "runtime-policy.toml")
	if err := os.WriteFile(policyPath, policy, 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(codexHome, "config.toml"), []byte("[features]\nmemories = true\n"), 0600); err != nil {
		t.Fatal(err)
	}
	overrides, err := RuntimeOverrides(Plan{RuntimePolicySource: policyPath})
	if err != nil {
		t.Fatal(err)
	}
	args := []string{"app-server"}
	for _, override := range overrides {
		args = append(args, "-c", override)
	}
	args = append(args, "--stdio")
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	command := exec.CommandContext(ctx, binary, args...)
	command.Env = append(os.Environ(), "CODEX_HOME="+codexHome)
	var stderr bytes.Buffer
	command.Stderr = &stderr
	stdin, err := command.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	stdout, err := command.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := command.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() {
		_ = command.Process.Kill()
		_ = command.Wait()
	}()
	requests := "{\"method\":\"initialize\",\"id\":1,\"params\":{\"clientInfo\":{\"name\":\"router-policy-test\",\"title\":\"Router Policy Test\",\"version\":\"1\"},\"capabilities\":{}}}\n" +
		"{\"method\":\"initialized\",\"params\":{}}\n" +
		"{\"method\":\"config/read\",\"id\":2,\"params\":{\"includeLayers\":false}}\n"
	if _, err := stdin.Write([]byte(requests)); err != nil {
		t.Fatal(err)
	}
	scanner := bufio.NewScanner(stdout)
	for scanner.Scan() {
		var message map[string]any
		if json.Unmarshal(scanner.Bytes(), &message) != nil || message["id"] != float64(2) {
			continue
		}
		result, ok := message["result"].(map[string]any)
		if !ok {
			t.Fatal("config/read result missing")
		}
		config, ok := result["config"].(map[string]any)
		if !ok || config["default_permissions"] != "persona-standard" {
			t.Fatal("runtime permission override missing")
		}
		features, ok := config["features"].(map[string]any)
		if !ok || features["memories"] != true {
			t.Fatal("user memory preference did not survive runtime overrides")
		}
		return
	}
	if err := scanner.Err(); err != nil {
		t.Fatal(err)
	}
	t.Fatalf("installed Codex did not return config/read: %s", stderr.String())
}

func TestRawChildOutputIsDiscarded(t *testing.T) {
	if os.Getenv("ROUTER_LAUNCHER_REDIRECT_HELPER") == "1" {
		if err := RedirectOutputToNull(); err != nil {
			os.Exit(2)
		}
		fmt.Fprint(os.Stdout, "synthetic raw stdout")
		fmt.Fprint(os.Stderr, "synthetic raw stderr")
		os.Exit(0)
	}
	command := exec.Command(os.Args[0], "-test.run=^TestRawChildOutputIsDiscarded$")
	command.Env = append(os.Environ(), "ROUTER_LAUNCHER_REDIRECT_HELPER=1")
	output, err := command.CombinedOutput()
	if err != nil {
		t.Fatal(err)
	}
	if len(output) != 0 {
		t.Fatal("raw child output was retained")
	}
}
