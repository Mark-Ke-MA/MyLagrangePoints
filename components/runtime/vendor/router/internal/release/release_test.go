package release

import (
	"codex-persona-router/internal/launcher"
	"codex-persona-router/internal/toolchain"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

type fixture struct {
	persona                                                                    string
	home, root, auth, approval, router, launcher, tool, config, launcherConfig string
	userConfigSeed, codexConfig, activeCodexConfig                             string
	ownerPolicy, readablePolicy, sourceManifest, state                         string
}

func makeFixture(t *testing.T) fixture {
	return makeFixtureForPersona(t, "test-beta", "Private_TestBeta_System")
}

func makeFixtureForPersona(t *testing.T, persona, workspaceName string) fixture {
	t.Helper()
	home := filepath.Join(t.TempDir(), "home")
	home, err := filepath.EvalSymlinks(filepath.Dir(home))
	if err != nil {
		t.Fatal(err)
	}
	home = filepath.Join(home, "home")
	oldOverride := canonicalHomeOverride
	canonicalHomeOverride = home
	t.Cleanup(func() { canonicalHomeOverride = oldOverride })
	root := filepath.Join(home, ".codex-router", "releases", persona, "r1")
	bin := filepath.Join(root, "bin")
	if err := os.MkdirAll(bin, 0700); err != nil {
		t.Fatal(err)
	}
	f := fixture{
		persona: persona,
		home:    home, root: root, auth: filepath.Join(root, "release-authorization.json"),
		approval:       filepath.Join(root, "activation-approval.json"),
		router:         filepath.Join(bin, "codex-persona-router.r1"),
		launcher:       filepath.Join(bin, "codex-appserver-launcher.r1"),
		tool:           filepath.Join(bin, "codex-release-tool.r1"),
		config:         filepath.Join(home, ".codex-router", "secrets", persona, "router.json"),
		launcherConfig: filepath.Join(home, ".codex-router", "secrets", persona, "launcher.json"),
		sourceManifest: filepath.Join(root, "source-manifest.sha256"),
		state:          filepath.Join(home, ".codex-router", "state", "personas", persona),
	}
	for _, dir := range []string{filepath.Dir(f.config), filepath.Dir(f.launcherConfig)} {
		if err := os.MkdirAll(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	for _, path := range []string{f.router, f.launcher, f.tool} {
		if err := os.WriteFile(path, []byte("#!/bin/sh\nexit 0\n"), 0500); err != nil {
			t.Fatal(err)
		}
	}
	codexBinary := filepath.Join(home, ".codex-router", "bin", "codex-0.146.0")
	if err := os.MkdirAll(filepath.Dir(codexBinary), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(codexBinary, []byte("#!/bin/sh\nexit 0\n"), 0500); err != nil {
		t.Fatal(err)
	}
	codexHome := filepath.Join(home, ".codex-homes", persona)
	pluginCache := filepath.Join(codexHome, "plugins", "cache")
	f.userConfigSeed = filepath.Join(home, ".codex-router", "secrets", persona, "codex-config", "r1.user-seed.toml")
	f.codexConfig = filepath.Join(home, ".codex-router", "secrets", persona, "codex-config", "r1.runtime-policy.toml")
	f.activeCodexConfig = filepath.Join(codexHome, "config.toml")
	f.ownerPolicy = filepath.Join(home, ".codex-owner-policy", persona, "applied-roots.txt")
	f.readablePolicy = filepath.Join(home, ".codex-owner-policy", persona, "applied-readable-roots.txt")
	codexSpace := filepath.Join(home, "Desktop", "CodexSpace")
	workspace := filepath.Join(codexSpace, workspaceName)
	publicInbox := filepath.Join(codexSpace, "Public_Inbox")
	publicTools := filepath.Join(codexSpace, "Public_Tools")
	for _, dir := range []string{f.state, codexHome, filepath.Join(codexHome, "app-server-control"), pluginCache, filepath.Dir(f.codexConfig), filepath.Dir(f.ownerPolicy), filepath.Join(home, ".codex-router", "interfaces", "main-history", persona), workspace, publicInbox, publicTools} {
		if err := os.MkdirAll(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(f.ownerPolicy, nil, 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(f.readablePolicy, nil, 0600); err != nil {
		t.Fatal(err)
	}
	// The canary is file content, not an identifier. It must never appear in
	// authorization or LaunchAgent material.
	routerRaw, _ := json.Marshal(map[string]any{
		"persona": persona, "state_dir": f.state, "codex_home": codexHome,
		"protected_main_title":      "主会话 - 测试",
		"database":                  filepath.Join(f.state, "router.sqlite3"),
		"health_socket":             filepath.Join(f.state, "health.sock"),
		"main_history_socket":       filepath.Join(f.home, ".codex-router", "interfaces", "main-history", persona, "history.sock"),
		"media_dir":                 filepath.Join(f.state, "media"),
		"default_main_model":        "gpt-5.6-terra",
		"default_main_effort":       "low",
		"default_main_service_tier": "default",
		"permission_profile":        "persona-standard",
		"main_approval_policy":      "on-request",
		"platform_approval_policy":  "never",
		"runtime_roots":             []string{workspace, publicInbox, publicTools},
		"telegram_config_file":      filepath.Join(filepath.Dir(f.config), "telegram.json"),
		"workspace":                 workspace, "synthetic": "DISCLOSURE-CANARY",
	})
	launcherRaw, _ := json.Marshal(map[string]any{
		"codex_binary": codexBinary, "unix_home": home, "codex_home": codexHome,
		"workspace":                     workspace,
		"control_socket":                filepath.Join(codexHome, "app-server-control", "app-server-control.sock"),
		"codex_user_config_seed_source": f.userConfigSeed,
		"codex_runtime_policy_source":   f.codexConfig,
		"owner_policy_source":           f.ownerPolicy,
		"synthetic":                     "DISCLOSURE-CANARY",
	})
	for path, raw := range map[string][]byte{f.config: routerRaw, f.launcherConfig: launcherRaw} {
		if err := os.WriteFile(path, raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	var toolchainRules strings.Builder
	for _, rule := range toolchain.FilesystemRules(home) {
		toolchainRules.WriteString("\"")
		toolchainRules.WriteString(rule.Path)
		toolchainRules.WriteString("\" = \"")
		toolchainRules.WriteString(rule.Access)
		toolchainRules.WriteString("\"\n")
	}
	userConfigRaw := []byte(
		"cli_auth_credentials_store = \"file\"\n" +
			"approval_policy = \"on-request\"\n" +
			"approvals_reviewer = \"user\"\n" +
			"web_search = \"live\"\n" +
			"service_tier = \"default\"\n" +
			"[analytics]\n" +
			"enabled = false\n" +
			"[features]\n" +
			"memories = true\n" +
			"[memories]\n" +
			"generate_memories = true\n" +
			"use_memories = true\n" +
			"[marketplaces.openai-primary-runtime]\n" +
			"source_type = \"local\"\n" +
			"source = \"" + filepath.Join(home, ".cache", "codex-runtimes", "codex-primary-runtime", "plugins", "openai-primary-runtime") + "\"\n" +
			"[plugins.\"pdf@openai-primary-runtime\"]\n" +
			"enabled = true\n" +
			"[plugins.\"presentations@openai-primary-runtime\"]\n" +
			"enabled = true\n",
	)
	codexConfigRaw := []byte(
		"default_permissions = \"persona-standard\"\n" +
			"[features.network_proxy]\n" +
			"enabled = true\n" +
			"domains = {}\n" +
			"[permissions.persona-standard]\n" +
			"extends = \":workspace\"\n" +
			"[permissions.persona-standard.workspace_roots]\n" +
			"\"" + workspace + "\" = true\n" +
			"\"" + publicInbox + "\" = true\n" +
			"\"" + publicTools + "\" = true\n" +
			"# BEGIN OWNER-MANAGED EXTRA WRITABLE ROOTS\n" +
			"# END OWNER-MANAGED EXTRA WRITABLE ROOTS\n" +
			"[permissions.persona-standard.filesystem]\n" +
			"\":root\" = \"deny\"\n" +
			"\":minimal\" = \"read\"\n" +
			toolchainRules.String() +
			"\"" + pluginCache + "\" = \"read\"\n" +
			"# BEGIN OWNER-MANAGED EXTRA READABLE ROOTS\n" +
			"# END OWNER-MANAGED EXTRA READABLE ROOTS\n" +
			"[permissions.persona-standard.network]\n" +
			"enabled = false\n" +
			"[permissions.persona-networked]\n" +
			"extends = \"persona-standard\"\n" +
			"[permissions.persona-networked.network]\n" +
			"enabled = true\n" +
			"allow_local_binding = false\n" +
			"[permissions.persona-networked.network.domains]\n" +
			"\"*\" = \"allow\"\n" +
			"[projects.\"" + workspace + "\"]\n" +
			"trust_level = \"trusted\"\n",
	)
	for path, raw := range map[string][]byte{
		f.userConfigSeed: userConfigRaw, f.activeCodexConfig: userConfigRaw,
		f.codexConfig: codexConfigRaw,
	} {
		if err := os.WriteFile(path, raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	tokenPath := filepath.Join(filepath.Dir(f.config), "telegram.token")
	if err := os.WriteFile(tokenPath, []byte("SYNTHETIC-TOKEN-CANARY"), 0600); err != nil {
		t.Fatal(err)
	}
	telegramRaw, _ := json.Marshal(map[string]any{
		"token_file":      tokenPath,
		"checkpoint_file": filepath.Join(f.state, "telegram-checkpoint.json"),
	})
	if err := os.WriteFile(filepath.Join(filepath.Dir(f.config), "telegram.json"), telegramRaw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(f.sourceManifest, []byte(strings.Repeat("b", 64)+"  cmd/router\n"), 0600); err != nil {
		t.Fatal(err)
	}
	return f
}

func testerUserConfigSeed() []byte {
	return []byte(
		"cli_auth_credentials_store = \"file\"\n" +
			"approval_policy = \"on-request\"\n" +
			"approvals_reviewer = \"user\"\n" +
			"web_search = \"live\"\n" +
			"service_tier = \"default\"\n" +
			"[analytics]\n" +
			"enabled = false\n" +
			"[features]\n" +
			"memories = false\n" +
			"[memories]\n" +
			"generate_memories = false\n" +
			"use_memories = false\n",
	)
}

func TestAuthorizationAcceptsTesterMinimalSeed(t *testing.T) {
	f := makeFixtureForPersona(t, "tester", "Private_Tester")
	template, err := os.ReadFile(filepath.Join("..", "..", "codex-home-config.tester.example.toml"))
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(f.userConfigSeed, template, 0600); err != nil {
		t.Fatal(err)
	}
	createFixtureAuthorization(t, f)
}

func TestAuthorizationRejectsProductionSeedForTester(t *testing.T) {
	f := makeFixtureForPersona(t, "tester", "Private_Tester")
	err := CreateAuthorization(f.auth, CreateOptions{
		Persona: f.persona, ReleaseID: "r1", SourceManifest: f.sourceManifest,
		RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
		ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
	})
	if err == nil {
		t.Fatal("release authorization accepted production memories and plugins for TESTER")
	}
}

func TestTesterSeedRejectsMemoryAndPluginDrift(t *testing.T) {
	tests := map[string]func(string) string{
		"memory enabled": func(raw string) string {
			return strings.Replace(raw, "memories = false", "memories = true", 1)
		},
		"memory setting missing": func(raw string) string {
			return strings.Replace(raw, "use_memories = false\n", "", 1)
		},
		"plugin section": func(raw string) string {
			return raw + "[plugins.\"pdf@openai-primary-runtime\"]\nenabled = true\n"
		},
		"marketplace section": func(raw string) string {
			return raw + "[marketplaces.openai-primary-runtime]\nsource_type = \"local\"\n"
		},
		"dotted plugin key": func(raw string) string {
			return "plugins.\"unexpected@example\".enabled = true\n" + raw
		},
		"inline plugin table": func(raw string) string {
			return "plugins = { unexpected = true }\n" + raw
		},
		"plugin array table": func(raw string) string {
			return raw + "[[plugins.unexpected]]\nenabled = true\n"
		},
	}
	for name, mutate := range tests {
		t.Run(name, func(t *testing.T) {
			f := makeFixtureForPersona(t, "tester", "Private_Tester")
			if err := os.WriteFile(f.userConfigSeed, []byte(mutate(string(testerUserConfigSeed()))), 0600); err != nil {
				t.Fatal(err)
			}
			if err := validateCodexUserSeedSource(f.userConfigSeed, f.persona); err == nil {
				t.Fatal("TESTER seed validator accepted forbidden memory or plugin drift")
			}
		})
	}
}

func TestProductionPersonaRejectsTesterSeed(t *testing.T) {
	f := makeFixture(t)
	if err := os.WriteFile(f.userConfigSeed, testerUserConfigSeed(), 0600); err != nil {
		t.Fatal(err)
	}
	if err := validateCodexUserSeedSource(f.userConfigSeed, f.persona); err == nil {
		t.Fatal("production persona seed validator accepted TESTER defaults")
	}
}

func createFixtureAuthorization(t *testing.T, f fixture) {
	t.Helper()
	err := CreateAuthorization(f.auth, CreateOptions{
		Persona: f.persona, ReleaseID: "r1", SourceManifest: f.sourceManifest,
		RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
		ConfigPath: f.config, LauncherConfigPath: f.launcherConfig,
		StateDir: f.state,
	})
	if err != nil {
		t.Fatal(err)
	}
	auth, err := LoadAuthorization(f.auth)
	if err != nil {
		t.Fatal(err)
	}
	authDigest, err := hashProtected(f.auth)
	if err != nil {
		t.Fatal(err)
	}
	if err := CreateApproval(f.approval, f.auth, authDigest, auth.SourceManifestSHA256); err != nil {
		t.Fatal(err)
	}
}

func TestAuthorizationBindsVersionedBinariesAndAllowsSecretsInPath(t *testing.T) {
	f := makeFixture(t)
	createFixtureAuthorization(t, f)
	auth, err := LoadAuthorization(f.auth)
	if err != nil {
		t.Fatal(err)
	}
	if auth.ReleaseID != "r1" || auth.RouterBinary != f.router {
		t.Fatal("authorization binding lost")
	}
	raw, err := os.ReadFile(f.auth)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(raw), "DISCLOSURE-CANARY") {
		t.Fatal("protected config content disclosed")
	}
	if err := AuthorizeInvocation(f.approval, f.router, f.config, "serve"); err != nil {
		t.Fatal(err)
	}
	if err := AuthorizeInvocation(f.approval, f.router, f.config, "reconcile"); err != nil {
		t.Fatal(err)
	}
	if err := AuthorizeLauncher(f.approval, f.launcher, f.launcherConfig); err != nil {
		t.Fatal(err)
	}
	for _, action := range []string{"", "bootstrap", "rotate", "rollback", "other"} {
		if err := AuthorizeInvocation(f.approval, f.router, f.config, action); err == nil {
			t.Fatal("unapproved release action accepted")
		}
	}
	if err := AuthorizeInvocation(f.approval, f.launcher, f.config, "reconcile"); err == nil {
		t.Fatal("reconcile accepted wrong release binary")
	}
	if err := AuthorizeInvocation(f.approval, f.router, f.launcherConfig, "reconcile"); err == nil {
		t.Fatal("reconcile accepted wrong protected config")
	}
	if err := AuthorizeInvocation(f.auth, f.router, f.config, "reconcile"); err == nil {
		t.Fatal("reconcile accepted authorization without activation approval")
	}
}

func TestAuthorizationRejectsCrossPersonaHistorySocket(t *testing.T) {
	f := makeFixture(t)
	raw, err := os.ReadFile(f.config)
	if err != nil {
		t.Fatal(err)
	}
	var config map[string]any
	if json.Unmarshal(raw, &config) != nil {
		t.Fatal("invalid fixture config")
	}
	config["main_history_socket"] = filepath.Join(f.home, ".codex-router", "interfaces", "main-history", "other-persona", "history.sock")
	raw, _ = json.Marshal(config)
	if err := os.WriteFile(f.config, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := CreateAuthorization(f.auth, CreateOptions{
		Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
		RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
		ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
	}); err == nil {
		t.Fatal("cross-persona history socket accepted")
	}
}

func TestMutableOwnerPolicyFeedsRuntimeOverridesWithoutEditingUserConfig(t *testing.T) {
	f := makeFixture(t)
	createFixtureAuthorization(t, f)
	extra := filepath.Join(f.home, "Desktop", "ClawSpace")
	readable := filepath.Join(f.home, ".codex-homes", "test-beta", "skills", ".system", "openai-docs")
	if err := os.Mkdir(extra, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(readable, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(f.ownerPolicy, []byte(extra+"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(f.readablePolicy, []byte(readable+"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	overrides, err := launcher.RuntimeOverrides(launcher.Plan{
		RuntimePolicySource: f.codexConfig,
		OwnerPolicy:         f.ownerPolicy,
		ReadablePolicy:      f.readablePolicy,
		UnixHome:            f.home,
		PolicyRoot:          filepath.Dir(f.ownerPolicy),
	})
	if err != nil {
		t.Fatal(err)
	}
	renderedText := strings.Join(overrides, "\n")
	if !strings.Contains(renderedText, `"`+extra+`"=true`) ||
		!strings.Contains(renderedText, `"`+readable+`"="read"`) ||
		strings.Contains(renderedText, "owner-maintenance") ||
		strings.Contains(renderedText, "marketplaces") || strings.Contains(renderedText, "plugins.") {
		t.Fatal("owner roots were not rendered into persona-standard")
	}
	if err := AuthorizeInvocation(f.approval, f.router, f.config, "serve"); err != nil {
		t.Fatal(err)
	}
}

func TestAuthorizationRejectsInvalidOwnerPolicyOrMissingMarkers(t *testing.T) {
	t.Run("invalid applied root", func(t *testing.T) {
		f := makeFixture(t)
		if err := os.WriteFile(f.ownerPolicy, []byte(filepath.Join(f.home, "missing")+"\n"), 0600); err != nil {
			t.Fatal(err)
		}
		if err := CreateAuthorization(f.auth, CreateOptions{
			Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
			RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
			ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
		}); err == nil {
			t.Fatal("invalid mutable owner policy accepted")
		}
	})
	t.Run("invalid applied readable root", func(t *testing.T) {
		f := makeFixture(t)
		if err := os.WriteFile(f.readablePolicy, []byte(filepath.Join(f.home, "missing")+"\n"), 0600); err != nil {
			t.Fatal(err)
		}
		if err := CreateAuthorization(f.auth, CreateOptions{
			Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
			RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
			ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
		}); err == nil {
			t.Fatal("invalid mutable readable policy accepted")
		}
	})
	t.Run("missing applied readable policy", func(t *testing.T) {
		f := makeFixture(t)
		if err := os.Remove(f.readablePolicy); err != nil {
			t.Fatal(err)
		}
		if err := CreateAuthorization(f.auth, CreateOptions{
			Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
			RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
			ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
		}); err == nil {
			t.Fatal("missing mutable readable policy accepted")
		}
	})
	t.Run("readable writable overlap", func(t *testing.T) {
		f := makeFixture(t)
		root := filepath.Join(f.home, "shared")
		if err := os.Mkdir(root, 0700); err != nil {
			t.Fatal(err)
		}
		for _, path := range []string{f.ownerPolicy, f.readablePolicy} {
			if err := os.WriteFile(path, []byte(root+"\n"), 0600); err != nil {
				t.Fatal(err)
			}
		}
		if err := CreateAuthorization(f.auth, CreateOptions{
			Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
			RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
			ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
		}); err == nil {
			t.Fatal("same root accepted as both readable and writable")
		}
	})
	t.Run("missing render markers", func(t *testing.T) {
		f := makeFixture(t)
		raw, err := os.ReadFile(f.codexConfig)
		if err != nil {
			t.Fatal(err)
		}
		raw = []byte(strings.ReplaceAll(string(raw), "# BEGIN OWNER-MANAGED EXTRA WRITABLE ROOTS\n", ""))
		raw = []byte(strings.ReplaceAll(string(raw), "# END OWNER-MANAGED EXTRA WRITABLE ROOTS\n", ""))
		if err := os.WriteFile(f.codexConfig, raw, 0600); err != nil {
			t.Fatal(err)
		}
		if err := CreateAuthorization(f.auth, CreateOptions{
			Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
			RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
			ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
		}); err == nil {
			t.Fatal("owner policy config without render markers accepted")
		}
	})
	t.Run("missing readable render markers", func(t *testing.T) {
		f := makeFixture(t)
		raw, err := os.ReadFile(f.codexConfig)
		if err != nil {
			t.Fatal(err)
		}
		raw = []byte(strings.ReplaceAll(string(raw), "# BEGIN OWNER-MANAGED EXTRA READABLE ROOTS\n", ""))
		raw = []byte(strings.ReplaceAll(string(raw), "# END OWNER-MANAGED EXTRA READABLE ROOTS\n", ""))
		if err := os.WriteFile(f.codexConfig, raw, 0600); err != nil {
			t.Fatal(err)
		}
		if err := CreateAuthorization(f.auth, CreateOptions{
			Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
			RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
			ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
		}); err == nil {
			t.Fatal("owner policy config without readable render markers accepted")
		}
	})
}

func TestAuthorizationRejectsInvalidMainExecutionDefaults(t *testing.T) {
	f := makeFixture(t)
	raw, err := os.ReadFile(f.config)
	if err != nil {
		t.Fatal(err)
	}
	var cfg map[string]any
	if json.Unmarshal(raw, &cfg) != nil {
		t.Fatal("fixture config decode failed")
	}
	cfg["default_main_effort"] = "invalid"
	raw, _ = json.Marshal(cfg)
	if err := os.WriteFile(f.config, raw, 0600); err != nil {
		t.Fatal(err)
	}
	err = CreateAuthorization(f.auth, CreateOptions{
		Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
		RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
		ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
	})
	if err == nil {
		t.Fatal("release authorization accepted invalid main execution defaults")
	}
}

func TestAuthorizationRejectsPluginRuntimeDrift(t *testing.T) {
	tests := map[string]struct {
		managed bool
		mutate  func(string, fixture) string
	}{
		"marketplace type": {mutate: func(raw string, _ fixture) string {
			return strings.Replace(raw, `source_type = "local"`, `source_type = "git"`, 1)
		}},
		"marketplace path": {mutate: func(raw string, f fixture) string {
			want := filepath.Join(f.home, ".cache", "codex-runtimes", "codex-primary-runtime", "plugins", "openai-primary-runtime")
			return strings.Replace(raw, want, filepath.Join(f.home, "other-runtime"), 1)
		}},
		"pdf disabled": {mutate: func(raw string, _ fixture) string {
			return strings.Replace(raw,
				`[plugins."pdf@openai-primary-runtime"]`+"\n"+`enabled = true`,
				`[plugins."pdf@openai-primary-runtime"]`+"\n"+`enabled = false`, 1)
		}},
		"presentations missing": {mutate: func(raw string, _ fixture) string {
			return strings.Replace(raw,
				`[plugins."presentations@openai-primary-runtime"]`+"\n"+`enabled = true`+"\n", "", 1)
		}},
		"persona plugin cache missing": {managed: true, mutate: func(raw string, f fixture) string {
			line := `"` + filepath.Join(f.home, ".codex-homes", "test-beta", "plugins", "cache") + `" = "read"` + "\n"
			return strings.Replace(raw, line, "", 1)
		}},
	}
	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			f := makeFixture(t)
			target := f.userConfigSeed
			if test.managed {
				target = f.codexConfig
			}
			raw, err := os.ReadFile(target)
			if err != nil {
				t.Fatal(err)
			}
			changed := test.mutate(string(raw), f)
			if changed == string(raw) {
				t.Fatal("fixture mutation did not apply")
			}
			if err := os.WriteFile(target, []byte(changed), 0600); err != nil {
				t.Fatal(err)
			}
			if err := CreateAuthorization(f.auth, CreateOptions{
				Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
				RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
				ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
			}); err == nil {
				t.Fatal("release authorization accepted plugin runtime drift")
			}
		})
	}
}

func TestAuthorizationRequiresOwnerSelectedManagedNetworkContract(t *testing.T) {
	scenarios := map[string]struct {
		old string
		new string
	}{
		"standard network enabled": {
			old: "[permissions.persona-standard.network]\nenabled = false",
			new: "[permissions.persona-standard.network]\nenabled = true",
		},
		"networked profile disabled": {
			old: "[permissions.persona-networked.network]\nenabled = true",
			new: "[permissions.persona-networked.network]\nenabled = false",
		},
		"networked profile wrong parent": {
			old: "extends = \"persona-standard\"",
			new: "extends = \":workspace\"",
		},
		"networked profile local binding": {
			old: "allow_local_binding = false",
			new: "allow_local_binding = true",
		},
		"networked profile missing public wildcard": {
			old: "\"*\" = \"allow\"\n",
			new: "",
		},
		"proxy disabled": {
			old: "[features.network_proxy]\nenabled = true",
			new: "[features.network_proxy]\nenabled = false",
		},
	}
	for name, scenario := range scenarios {
		t.Run(name, func(t *testing.T) {
			f := makeFixture(t)
			raw, err := os.ReadFile(f.codexConfig)
			if err != nil {
				t.Fatal(err)
			}
			changed := strings.Replace(string(raw), scenario.old, scenario.new, 1)
			if changed == string(raw) {
				t.Fatal("fixture replacement missed")
			}
			if err := os.WriteFile(f.codexConfig, []byte(changed), 0600); err != nil {
				t.Fatal(err)
			}
			err = CreateAuthorization(f.auth, CreateOptions{
				Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
				RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
				ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
			})
			if err == nil {
				t.Fatal("release authorization accepted unsafe network contract")
			}
		})
	}
}

func TestAuthorizationRequiresExactDeveloperToolchainBaseline(t *testing.T) {
	for _, rule := range toolchain.FilesystemRules("/Users/example") {
		rule := rule
		t.Run(filepath.Base(rule.Path)+"_"+rule.Access, func(t *testing.T) {
			f := makeFixture(t)
			raw, err := os.ReadFile(f.codexConfig)
			if err != nil {
				t.Fatal(err)
			}
			fixturePath := strings.Replace(rule.Path, "/Users/example", f.home, 1)
			line := "\"" + fixturePath + "\" = \"" + rule.Access + "\"\n"
			changed := strings.Replace(string(raw), line, "", 1)
			if changed == string(raw) {
				t.Fatal("fixture toolchain rule missing")
			}
			if err := os.WriteFile(f.codexConfig, []byte(changed), 0600); err != nil {
				t.Fatal(err)
			}
			err = CreateAuthorization(f.auth, CreateOptions{
				Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
				RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
				ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
			})
			if err == nil {
				t.Fatal("release authorization accepted incomplete toolchain baseline")
			}
		})
	}
}

func TestAuthorizationRejectsAdditionalNetworkAllowOrDangerousProxyEscape(t *testing.T) {
	scenarios := map[string]string{
		"extra profile":       "\n[permissions.unreviewed]\nextends = \":workspace\"\n",
		"retired maintenance": "\n[permissions.owner-maintenance]\nextends = \"persona-standard\"\n",
		"extra profile allow": "\n[permissions.persona-networked.network.domains]\n\"localhost\" = \"allow\"\n",
		"dangerous proxy":     "\n[permissions.persona-networked.network]\ndangerously_allow_all_unix_sockets = true\n",
		"extra writable root": "\n[permissions.persona-standard.workspace_roots]\n\"/private/extra\" = true\n",
		"extra readable root": "\n[permissions.persona-standard.filesystem]\n\"/private/extra\" = \"read\"\n",
	}
	for name, addition := range scenarios {
		t.Run(name, func(t *testing.T) {
			f := makeFixture(t)
			raw, err := os.ReadFile(f.codexConfig)
			if err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(f.codexConfig, append(raw, []byte(addition)...), 0600); err != nil {
				t.Fatal(err)
			}
			err = CreateAuthorization(f.auth, CreateOptions{
				Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
				RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
				ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
			})
			if err == nil {
				t.Fatal("release authorization accepted unsafe network expansion")
			}
		})
	}
}

func TestAuthorizationRejectsIncompleteOrExtraRuntimeRoots(t *testing.T) {
	for _, scenario := range []string{"missing-public-tools", "extra-root"} {
		t.Run(scenario, func(t *testing.T) {
			f := makeFixture(t)
			raw, err := os.ReadFile(f.config)
			if err != nil {
				t.Fatal(err)
			}
			var cfg map[string]any
			if json.Unmarshal(raw, &cfg) != nil {
				t.Fatal("fixture config decode failed")
			}
			roots := cfg["runtime_roots"].([]any)
			if scenario == "missing-public-tools" {
				cfg["runtime_roots"] = roots[:2]
			} else {
				extra := filepath.Join(f.home, "Desktop", "CodexSpace", "Public_Other")
				if err := os.Mkdir(extra, 0700); err != nil {
					t.Fatal(err)
				}
				cfg["runtime_roots"] = append(roots, extra)
			}
			raw, _ = json.Marshal(cfg)
			if err := os.WriteFile(f.config, raw, 0600); err != nil {
				t.Fatal(err)
			}
			err = CreateAuthorization(f.auth, CreateOptions{
				Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
				RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
				ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
			})
			if err == nil {
				t.Fatal("release authorization accepted invalid runtime roots")
			}
		})
	}
}

func TestActivationApprovalIsSeparateReviewedNoClobberStep(t *testing.T) {
	f := makeFixture(t)
	err := CreateAuthorization(f.auth, CreateOptions{
		Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
		RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
		ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
	})
	if err != nil {
		t.Fatal(err)
	}
	auth, err := LoadAuthorization(f.auth)
	if err != nil {
		t.Fatal(err)
	}
	authDigest, err := hashProtected(f.auth)
	if err != nil {
		t.Fatal(err)
	}
	if err := CreateApproval(f.approval, f.auth, authDigest, strings.Repeat("0", 64)); err == nil {
		t.Fatal("unreviewed source digest approved")
	}
	if err := CreateApproval(f.approval, f.auth, strings.Repeat("0", 64), auth.SourceManifestSHA256); err == nil {
		t.Fatal("unreviewed authorization digest approved")
	}
	if err := CreateApproval(f.approval, f.auth, authDigest, auth.SourceManifestSHA256); err != nil {
		t.Fatal(err)
	}
	if _, _, err := LoadApproval(f.approval); err != nil {
		t.Fatal(err)
	}
	if err := CreateApproval(f.approval, f.auth, authDigest, auth.SourceManifestSHA256); err == nil {
		t.Fatal("activation approval overwritten")
	}
}

func TestAuthorizationRejectsTamperSymlinkAndBroadModes(t *testing.T) {
	t.Run("binary tamper", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		if err := os.Chmod(f.router, 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(f.router, []byte("changed"), 0500); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(f.router, 0500); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadAuthorization(f.auth); err == nil {
			t.Fatal("tampered binary accepted")
		}
	})
	t.Run("authorization mode", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		if err := os.Chmod(f.auth, 0644); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadAuthorization(f.auth); err == nil {
			t.Fatal("broad authorization accepted")
		}
	})
	t.Run("binary directory mode", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		if err := os.Chmod(filepath.Dir(f.router), 0755); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadAuthorization(f.auth); err == nil {
			t.Fatal("broad release binary directory accepted")
		}
	})
	t.Run("Codex binary directory mode", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		codexBinDir := filepath.Join(f.home, ".codex-router", "bin")
		if err := os.Chmod(codexBinDir, 0755); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadAuthorization(f.auth); err == nil {
			t.Fatal("broad Codex binary directory accepted")
		}
	})
	t.Run("transitive config tamper", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		telegramPath := filepath.Join(filepath.Dir(f.config), "telegram.json")
		if err := os.WriteFile(telegramPath, []byte(`{"changed":true}`), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadAuthorization(f.auth); err == nil {
			t.Fatal("tampered platform config accepted")
		}
	})
	t.Run("Codex permission config tamper", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		if err := os.WriteFile(f.codexConfig, []byte("default_permissions = \":danger-full-access\"\n"), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadAuthorization(f.auth); err == nil {
			t.Fatal("tampered Codex permission config accepted")
		}
	})
	t.Run("active user config is mutable", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		if err := os.WriteFile(f.activeCodexConfig, []byte("[features]\nmemories = true\n"), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadAuthorization(f.auth); err != nil {
			t.Fatal("staged release could not be reviewed independently of active config")
		}
		if err := AuthorizeInvocation(f.approval, f.router, f.config, "serve"); err != nil {
			t.Fatal("router rejected user-owned Codex config changes")
		}
	})
	t.Run("managed keys in active user config", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		if err := os.WriteFile(f.activeCodexConfig, []byte("default_permissions = \":danger-full-access\"\n[features]\nmemories = true\n"), 0600); err != nil {
			t.Fatal(err)
		}
		if err := AuthorizeInvocation(f.approval, f.router, f.config, "serve"); err == nil {
			t.Fatal("router accepted managed keys in user config")
		}
	})
	t.Run("source manifest tamper", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		if err := os.WriteFile(f.sourceManifest, []byte(strings.Repeat("c", 64)+"  cmd/changed\n"), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadAuthorization(f.auth); err == nil {
			t.Fatal("tampered source manifest accepted")
		}
	})
	t.Run("binary symlink", func(t *testing.T) {
		f := makeFixture(t)
		if err := os.Remove(f.router); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(f.launcher, f.router); err != nil {
			t.Fatal(err)
		}
		if err := CreateAuthorization(f.auth, CreateOptions{
			Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
			RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
			ConfigPath: f.config, LauncherConfigPath: f.launcherConfig,
			StateDir: f.state,
		}); err == nil {
			t.Fatal("symlink binary accepted")
		}
	})
}

func TestAuthorizationRejectsTransitivePlatformPathEscape(t *testing.T) {
	f := makeFixture(t)
	outside := filepath.Join(f.home, "outside")
	if err := os.MkdirAll(outside, 0700); err != nil {
		t.Fatal(err)
	}
	escaped := filepath.Join(outside, "telegram.json")
	raw, _ := json.Marshal(map[string]any{
		"token_file":      filepath.Join(filepath.Dir(f.config), "telegram.token"),
		"checkpoint_file": filepath.Join(f.state, "checkpoint"),
	})
	if err := os.WriteFile(escaped, raw, 0600); err != nil {
		t.Fatal(err)
	}
	var top map[string]any
	topRaw, _ := os.ReadFile(f.config)
	if err := json.Unmarshal(topRaw, &top); err != nil {
		t.Fatal(err)
	}
	top["telegram_config_file"] = escaped
	topRaw, _ = json.Marshal(top)
	if err := os.WriteFile(f.config, topRaw, 0600); err != nil {
		t.Fatal(err)
	}
	if err := CreateAuthorization(f.auth, CreateOptions{
		Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
		RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
		ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
	}); err == nil {
		t.Fatal("escaped transitive platform config accepted")
	}
}

func TestAuthorizationRejectsWorkspaceAndCodexBinaryEscape(t *testing.T) {
	t.Run("sibling workspace", func(t *testing.T) {
		f := makeFixture(t)
		sibling := filepath.Join(f.home, "Desktop", "CodexSpace", "Private_Other_System")
		if err := os.MkdirAll(sibling, 0700); err != nil {
			t.Fatal(err)
		}
		for _, path := range []string{f.config, f.launcherConfig} {
			var value map[string]any
			raw, _ := os.ReadFile(path)
			if err := json.Unmarshal(raw, &value); err != nil {
				t.Fatal(err)
			}
			value["workspace"] = sibling
			raw, _ = json.Marshal(value)
			if err := os.WriteFile(path, raw, 0600); err != nil {
				t.Fatal(err)
			}
		}
		if err := CreateAuthorization(f.auth, CreateOptions{
			Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
			RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
			ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
		}); err == nil {
			t.Fatal("sibling persona workspace accepted")
		}
	})
	t.Run("arbitrary Codex binary", func(t *testing.T) {
		f := makeFixture(t)
		outside := filepath.Join(f.home, "arbitrary-codex")
		if err := os.WriteFile(outside, []byte("#!/bin/sh\n"), 0500); err != nil {
			t.Fatal(err)
		}
		var value map[string]any
		raw, _ := os.ReadFile(f.launcherConfig)
		if err := json.Unmarshal(raw, &value); err != nil {
			t.Fatal(err)
		}
		value["codex_binary"] = outside
		raw, _ = json.Marshal(value)
		if err := os.WriteFile(f.launcherConfig, raw, 0600); err != nil {
			t.Fatal(err)
		}
		if err := CreateAuthorization(f.auth, CreateOptions{
			Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
			RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
			ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
		}); err == nil {
			t.Fatal("arbitrary Codex binary accepted")
		}
	})
	t.Run("Codex config source outside release scope", func(t *testing.T) {
		f := makeFixture(t)
		outside := filepath.Join(f.home, "outside.toml")
		if err := os.WriteFile(outside, []byte("config\n"), 0600); err != nil {
			t.Fatal(err)
		}
		var value map[string]any
		raw, _ := os.ReadFile(f.launcherConfig)
		if err := json.Unmarshal(raw, &value); err != nil {
			t.Fatal(err)
		}
		value["codex_runtime_policy_source"] = outside
		raw, _ = json.Marshal(value)
		if err := os.WriteFile(f.launcherConfig, raw, 0600); err != nil {
			t.Fatal(err)
		}
		if err := CreateAuthorization(f.auth, CreateOptions{
			Persona: "test-beta", ReleaseID: "r1", SourceManifest: f.sourceManifest,
			RouterBinary: f.router, LauncherBinary: f.launcher, ReleaseToolBinary: f.tool,
			ConfigPath: f.config, LauncherConfigPath: f.launcherConfig, StateDir: f.state,
		}); err == nil {
			t.Fatal("Codex config source escaped release scope")
		}
	})
}

func TestReleasePlatformModeRequiresExplicitGUIOnly(t *testing.T) {
	if !validReleasePlatformMode("gui-only", "", "") ||
		validReleasePlatformMode("gui-only", "/private/telegram", "") {
		t.Fatal("explicit GUI-only shape rejected or widened")
	}
	if !validReleasePlatformMode("bridged", "", "/private/feishu") ||
		validReleasePlatformMode("bridged", "", "") ||
		validReleasePlatformMode("", "", "") ||
		validReleasePlatformMode("unknown", "", "") {
		t.Fatal("missing or unknown release platform shape accepted")
	}
}

func TestMaterializeAndExactStructuralPreflight(t *testing.T) {
	f := makeFixture(t)
	createFixtureAuthorization(t, f)
	_, auth, err := LoadApproval(f.approval)
	if err != nil {
		t.Fatal(err)
	}
	out := filepath.Join(f.root, "launchd")
	got, err := Materialize(f.approval, out, "test-beta")
	if err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{got.RouterPath, got.AppServerPath} {
		info, err := os.Lstat(path)
		if err != nil || !info.Mode().IsRegular() || info.Mode().Perm() != 0600 {
			t.Fatal("materialized plist mode/type wrong")
		}
		raw, _ := os.ReadFile(path)
		text := string(raw)
		if strings.Contains(text, "DISCLOSURE-CANARY") ||
			strings.Contains(text, "--test-only-gate") ||
			strings.Contains(text, "--candidate-marker") ||
			strings.Contains(text, "codex-main-control") ||
			strings.Contains(text, "--operator-approval") ||
			strings.Contains(text, "--action</string><string>rotate") ||
			strings.Contains(text, "<true/>") && strings.Contains(text, "<key>Disabled</key><true/>") {
			t.Fatal("unsafe materialized plist")
		}
		if !strings.Contains(text, "<string>/dev/null</string>") {
			t.Fatal("raw output not discarded")
		}
		if strings.Count(text, "<key>RunAtLoad</key><true/>") != 1 ||
			strings.Count(text, "<key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>") != 1 ||
			strings.Count(text, "<key>ThrottleInterval</key><integer>10</integer>") != 1 ||
			strings.Count(text, "<key>ExitTimeOut</key><integer>135</integer>") != 1 {
			t.Fatal("LaunchAgent restart policy missing or ambiguous")
		}
	}
	routerRaw, _ := os.ReadFile(got.RouterPath)
	if !strings.Contains(string(routerRaw), "<string>"+f.router+"</string>") ||
		strings.Contains(string(routerRaw), "<key>WorkingDirectory</key>") ||
		strings.Contains(string(routerRaw), "<key>EnvironmentVariables</key>") {
		t.Fatal("router plist shape changed")
	}
	appRaw, _ := os.ReadFile(got.AppServerPath)
	appText := string(appRaw)
	programBlock := "  <key>ProgramArguments</key>\n  <array>\n" +
		"    <string>/usr/bin/env</string>\n" +
		"    <string>-i</string>\n"
	for _, value := range toolchain.Environment(f.home, auth.CodexHome) {
		programBlock += "    <string>" + value + "</string>\n"
	}
	programBlock += "    <string>" + auth.CodexBinary + "</string>\n" +
		"    <string>app-server</string>\n"
	overrides, err := launcher.RuntimeOverrides(launcher.Plan{
		RuntimePolicySource: auth.CodexRuntimePolicy,
		OwnerPolicy:         auth.OwnerPolicy,
		ReadablePolicy:      f.readablePolicy,
		UnixHome:            f.home,
		PolicyRoot:          filepath.Dir(auth.OwnerPolicy),
	})
	if err != nil {
		t.Fatal(err)
	}
	for _, override := range overrides {
		programBlock += "    <string>-c</string>\n" +
			"    <string>" + strings.ReplaceAll(override, `"`, "&#34;") + "</string>\n"
	}
	programBlock += "    <string>--remote-control</string>\n" +
		"    <string>--listen</string>\n" +
		"    <string>unix://" + auth.ControlSocket + "</string>\n" +
		"  </array>\n"
	if strings.Count(appText, programBlock) != 1 ||
		strings.Count(appText, "<key>WorkingDirectory</key><string>"+auth.Workspace+"</string>") != 1 ||
		strings.Contains(appText, "<key>EnvironmentVariables</key>") {
		t.Fatalf("app-server plist exact binary/argv/cwd/environment shape lost\nwant block:\n%s\ngot:\n%s", programBlock, appText)
	}
	for _, forbidden := range []string{auth.LauncherBinary, auth.LauncherConfigPath, "--release-approval"} {
		if strings.Contains(appText, forbidden) {
			t.Fatal("app-server plist still invokes launcher chain")
		}
	}
	if err := Preflight(f.approval, got, "test-beta"); err != nil {
		t.Fatal(err)
	}
}

func TestPreflightRejectsAnyShapeDriftCrossReleaseAndModes(t *testing.T) {
	t.Run("extra argument", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		got, err := Materialize(f.approval, filepath.Join(f.root, "launchd"), "test-beta")
		if err != nil {
			t.Fatal(err)
		}
		raw, _ := os.ReadFile(got.RouterPath)
		raw = []byte(strings.Replace(string(raw), "</array>", "<string>--test-only-gate</string></array>", 1))
		if err := os.WriteFile(got.RouterPath, raw, 0600); err != nil {
			t.Fatal(err)
		}
		if err := Preflight(f.approval, got, "test-beta"); err == nil {
			t.Fatal("extra argument accepted")
		}
	})
	t.Run("mode", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		got, err := Materialize(f.approval, filepath.Join(f.root, "launchd"), "test-beta")
		if err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(got.RouterPath, 0644); err != nil {
			t.Fatal(err)
		}
		if err := Preflight(f.approval, got, "test-beta"); err == nil {
			t.Fatal("broad plist accepted")
		}
	})
	t.Run("missing exit timeout", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		got, err := Materialize(f.approval, filepath.Join(f.root, "launchd"), "test-beta")
		if err != nil {
			t.Fatal(err)
		}
		raw, _ := os.ReadFile(got.RouterPath)
		raw = []byte(strings.Replace(string(raw), "  <key>ExitTimeOut</key><integer>135</integer>\n", "", 1))
		if err := os.WriteFile(got.RouterPath, raw, 0600); err != nil {
			t.Fatal(err)
		}
		if err := Preflight(f.approval, got, "test-beta"); err == nil {
			t.Fatal("missing router exit timeout accepted")
		}
	})
	t.Run("changed exit timeout", func(t *testing.T) {
		f := makeFixture(t)
		createFixtureAuthorization(t, f)
		got, err := Materialize(f.approval, filepath.Join(f.root, "launchd"), "test-beta")
		if err != nil {
			t.Fatal(err)
		}
		raw, _ := os.ReadFile(got.AppServerPath)
		raw = []byte(strings.Replace(string(raw), "<key>ExitTimeOut</key><integer>135</integer>", "<key>ExitTimeOut</key><integer>30</integer>", 1))
		if err := os.WriteFile(got.AppServerPath, raw, 0600); err != nil {
			t.Fatal(err)
		}
		if err := Preflight(f.approval, got, "test-beta"); err == nil {
			t.Fatal("changed app-server exit timeout accepted")
		}
	})
}

func TestPreflightRejectsAppServerRuntimeBoundaryDrift(t *testing.T) {
	tests := []struct {
		name   string
		mutate func(string, Authorization, fixture) string
	}{
		{
			name: "missing working directory",
			mutate: func(raw string, auth Authorization, _ fixture) string {
				return strings.Replace(raw,
					"  <key>WorkingDirectory</key><string>"+auth.Workspace+"</string>\n", "", 1)
			},
		},
		{
			name: "changed working directory",
			mutate: func(raw string, auth Authorization, _ fixture) string {
				return strings.Replace(raw, auth.Workspace, auth.Workspace+"-changed", 1)
			},
		},
		{
			name: "missing environment assignment",
			mutate: func(raw string, _ Authorization, _ fixture) string {
				return strings.Replace(raw, "    <string>LANG=en_US.UTF-8</string>\n", "", 1)
			},
		},
		{
			name: "changed environment assignment",
			mutate: func(raw string, _ Authorization, _ fixture) string {
				return strings.Replace(raw, "en_US.UTF-8", "C", 1)
			},
		},
		{
			name: "reordered environment assignments",
			mutate: func(raw string, auth Authorization, f fixture) string {
				path := toolchain.Environment(f.home, auth.CodexHome)[3]
				old := "    <string>LANG=en_US.UTF-8</string>\n" +
					"    <string>" + path + "</string>\n"
				reordered := "    <string>" + path + "</string>\n" +
					"    <string>LANG=en_US.UTF-8</string>\n"
				return strings.Replace(raw, old, reordered, 1)
			},
		},
		{
			name: "missing env isolation flag",
			mutate: func(raw string, _ Authorization, _ fixture) string {
				return strings.Replace(raw, "    <string>-i</string>\n", "", 1)
			},
		},
		{
			name: "changed environment scrubber",
			mutate: func(raw string, _ Authorization, _ fixture) string {
				return strings.Replace(raw, "<string>/usr/bin/env</string>", "<string>/other/env</string>", 1)
			},
		},
		{
			name: "missing remote control argument",
			mutate: func(raw string, _ Authorization, _ fixture) string {
				return strings.Replace(raw, "    <string>--remote-control</string>\n", "", 1)
			},
		},
		{
			name: "changed remote control argument",
			mutate: func(raw string, _ Authorization, _ fixture) string {
				return strings.Replace(raw, "<string>--remote-control</string>", "<string>--other-control</string>", 1)
			},
		},
		{
			name: "reordered remote control argument",
			mutate: func(raw string, _ Authorization, _ fixture) string {
				old := "    <string>--remote-control</string>\n" +
					"    <string>--listen</string>\n"
				reordered := "    <string>--listen</string>\n" +
					"    <string>--remote-control</string>\n"
				return strings.Replace(raw, old, reordered, 1)
			},
		},
		{
			name: "missing argument",
			mutate: func(raw string, _ Authorization, _ fixture) string {
				return strings.Replace(raw, "    <string>--listen</string>\n", "", 1)
			},
		},
		{
			name: "changed argument",
			mutate: func(raw string, _ Authorization, _ fixture) string {
				return strings.Replace(raw, "<string>app-server</string>", "<string>other-command</string>", 1)
			},
		},
		{
			name: "changed binary",
			mutate: func(raw string, auth Authorization, _ fixture) string {
				return strings.Replace(raw, auth.CodexBinary, auth.CodexBinary+"-changed", 1)
			},
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			f := makeFixture(t)
			createFixtureAuthorization(t, f)
			_, auth, err := LoadApproval(f.approval)
			if err != nil {
				t.Fatal(err)
			}
			got, err := Materialize(f.approval, filepath.Join(f.root, "launchd"), "test-beta")
			if err != nil {
				t.Fatal(err)
			}
			raw, err := os.ReadFile(got.AppServerPath)
			if err != nil {
				t.Fatal(err)
			}
			changed := test.mutate(string(raw), auth, f)
			if changed == string(raw) {
				t.Fatal("test mutation did not change plist")
			}
			if err := os.WriteFile(got.AppServerPath, []byte(changed), 0600); err != nil {
				t.Fatal(err)
			}
			if err := Preflight(f.approval, got, "test-beta"); err == nil {
				t.Fatal("app-server runtime boundary drift accepted")
			}
		})
	}
}

func TestPreflightAcceptsExactInstalledCopiesUnderNonWritableLaunchAgentsDir(t *testing.T) {
	f := makeFixture(t)
	createFixtureAuthorization(t, f)
	generated, err := Materialize(f.approval, filepath.Join(f.root, "launchd"), "test-beta")
	if err != nil {
		t.Fatal(err)
	}
	installedDir := filepath.Join(f.home, "Library", "LaunchAgents")
	if err := os.MkdirAll(installedDir, 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(installedDir, 0755); err != nil {
		t.Fatal(err)
	}
	installed := Materialized{
		RouterPath:    filepath.Join(installedDir, filepath.Base(generated.RouterPath)),
		AppServerPath: filepath.Join(installedDir, filepath.Base(generated.AppServerPath)),
	}
	for source, target := range map[string]string{
		generated.RouterPath: installed.RouterPath, generated.AppServerPath: installed.AppServerPath,
	} {
		raw, err := os.ReadFile(source)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(target, raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	if err := Preflight(f.approval, installed, "test-beta"); err != nil {
		t.Fatal(err)
	}
	substituteDir := filepath.Join(f.home, "Library", "OtherAgents")
	if err := os.MkdirAll(substituteDir, 0755); err != nil {
		t.Fatal(err)
	}
	substitute := Materialized{
		RouterPath:    filepath.Join(substituteDir, filepath.Base(installed.RouterPath)),
		AppServerPath: filepath.Join(substituteDir, filepath.Base(installed.AppServerPath)),
	}
	for source, target := range map[string]string{
		installed.RouterPath: substitute.RouterPath, installed.AppServerPath: substitute.AppServerPath,
	} {
		raw, _ := os.ReadFile(source)
		if err := os.WriteFile(target, raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	if err := Preflight(f.approval, substitute, "test-beta"); err == nil {
		t.Fatal("non-canonical installed copy accepted")
	}
}

func TestInstallAppServerLaunchAgentRefreshesOwnerPolicyArgs(t *testing.T) {
	f := makeFixture(t)
	createFixtureAuthorization(t, f)
	generated, err := Materialize(f.approval, filepath.Join(f.root, "launchd"), "test-beta")
	if err != nil {
		t.Fatal(err)
	}
	installedDir := filepath.Join(f.home, "Library", "LaunchAgents")
	if err := os.MkdirAll(installedDir, 0755); err != nil {
		t.Fatal(err)
	}
	for source, target := range map[string]string{
		generated.RouterPath:    filepath.Join(installedDir, filepath.Base(generated.RouterPath)),
		generated.AppServerPath: filepath.Join(installedDir, filepath.Base(generated.AppServerPath)),
	} {
		raw, err := os.ReadFile(source)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(target, raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	extra := filepath.Join(f.home, "Desktop", "ClawSpace")
	if err := os.Mkdir(extra, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(f.ownerPolicy, []byte(extra+"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := InstallAppServerLaunchAgent(f.approval); err != nil {
		t.Fatal(err)
	}
	installedApp := filepath.Join(installedDir, filepath.Base(generated.AppServerPath))
	raw, err := os.ReadFile(installedApp)
	if err != nil || !strings.Contains(string(raw), extra) {
		t.Fatalf("dynamic owner root was not installed: err=%v", err)
	}
	if err := Preflight(f.approval, Materialized{
		RouterPath:    filepath.Join(installedDir, filepath.Base(generated.RouterPath)),
		AppServerPath: installedApp,
	}, "test-beta"); err != nil {
		t.Fatal(err)
	}
}

func TestMaterializeRejectsEscapePlaceholderAndOverwrite(t *testing.T) {
	f := makeFixture(t)
	createFixtureAuthorization(t, f)
	if _, err := Materialize(f.approval, filepath.Join(t.TempDir(), "outside"), "test-beta"); err == nil {
		t.Fatal("release output escape accepted")
	}
	if _, err := Materialize(f.approval, filepath.Join(f.root, "launchd"), "PERSONA value"); err == nil {
		t.Fatal("placeholder label accepted")
	}
	out := filepath.Join(f.root, "launchd")
	if _, err := Materialize(f.approval, out, "test-beta"); err != nil {
		t.Fatal(err)
	}
	if _, err := Materialize(f.approval, out, "test-beta"); err == nil {
		t.Fatal("existing materialization overwritten")
	}
}

func TestAuthorizationErrorDoesNotContainProtectedValues(t *testing.T) {
	f := makeFixture(t)
	createFixtureAuthorization(t, f)
	err := AuthorizeInvocation(f.approval, f.router, f.config, "bootstrap")
	if err == nil {
		t.Fatal("expected rejection")
	}
	if strings.Contains(err.Error(), "DISCLOSURE-CANARY") || errors.Is(err, os.ErrPermission) {
		t.Fatal("release error disclosed protected material")
	}
}
