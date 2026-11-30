package release

import (
	"bytes"
	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/launcher"
	"codex-persona-router/internal/maincontrol"
	"codex-persona-router/internal/ownerpolicy"
	"codex-persona-router/internal/securefs"
	"codex-persona-router/internal/toolchain"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
)

const (
	SchemaVersion                 = 5
	LaunchAgentExitTimeOutSeconds = 135
	testerPersona                   = "tester"
)

var releaseIDPattern = regexp.MustCompile(`\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z`)
var personaPattern = regexp.MustCompile(`\A[A-Za-z0-9][A-Za-z0-9_-]{0,63}\z`)

// Tests in this package replace these unexported values with a private fixture
// root. Production binaries have no setter and always use the canonical home.
var canonicalHomeOverride string

// Authorization is the protected, persona-specific promotion boundary. It is
// created only after all versioned binaries exist. Runtime validation hashes
// the executable again, so a candidate binary cannot borrow another release's
// authorization.
type Authorization struct {
	SchemaVersion             int    `json:"schema_version"`
	Persona                   string `json:"persona"`
	ReleaseID                 string `json:"release_id"`
	SourceManifest            string `json:"source_manifest"`
	SourceManifestSHA256      string `json:"source_manifest_sha256"`
	RouterBinary              string `json:"router_binary"`
	RouterSHA256              string `json:"router_sha256"`
	LauncherBinary            string `json:"launcher_binary"`
	LauncherSHA256            string `json:"launcher_sha256"`
	ReleaseToolBinary         string `json:"release_tool_binary"`
	ReleaseToolSHA256         string `json:"release_tool_sha256"`
	ConfigPath                string `json:"config_path"`
	ConfigSHA256              string `json:"config_sha256"`
	LauncherConfigPath        string `json:"launcher_config_path"`
	LauncherConfigSHA256      string `json:"launcher_config_sha256"`
	TelegramConfigPath        string `json:"telegram_config_path,omitempty"`
	TelegramConfigSHA256      string `json:"telegram_config_sha256,omitempty"`
	FeishuConfigPath          string `json:"feishu_config_path,omitempty"`
	FeishuConfigSHA256        string `json:"feishu_config_sha256,omitempty"`
	CodexBinary               string `json:"codex_binary"`
	CodexSHA256               string `json:"codex_sha256"`
	CodexUserConfigSeed       string `json:"codex_user_config_seed_source"`
	CodexUserConfigSeedSHA256 string `json:"codex_user_config_seed_sha256"`
	CodexRuntimePolicy        string `json:"codex_runtime_policy_source"`
	CodexRuntimePolicySHA256  string `json:"codex_runtime_policy_sha256"`
	OwnerPolicy               string `json:"owner_policy_source"`
	StateDir                  string `json:"state_dir"`
	Database                  string `json:"database"`
	HealthSocket              string `json:"health_socket"`
	HistorySocket             string `json:"main_history_socket"`
	MediaDir                  string `json:"media_dir"`
	CodexHome                 string `json:"codex_home"`
	Workspace                 string `json:"workspace"`
	ControlSocket             string `json:"control_socket"`
}

type CreateOptions struct {
	Persona, ReleaseID, SourceManifest              string
	RouterBinary, LauncherBinary, ReleaseToolBinary string
	ConfigPath, LauncherConfigPath, StateDir        string
}

type Approval struct {
	SchemaVersion                int    `json:"schema_version"`
	Persona                      string `json:"persona"`
	ReleaseID                    string `json:"release_id"`
	AuthorizationPath            string `json:"authorization_path"`
	AuthorizationSHA256          string `json:"authorization_sha256"`
	ReviewedSourceManifestSHA256 string `json:"reviewed_source_manifest_sha256"`
}

func CreateAuthorization(path string, options CreateOptions) error {
	auth := Authorization{
		SchemaVersion:      SchemaVersion,
		Persona:            options.Persona,
		ReleaseID:          options.ReleaseID,
		SourceManifest:     options.SourceManifest,
		RouterBinary:       options.RouterBinary,
		LauncherBinary:     options.LauncherBinary,
		ReleaseToolBinary:  options.ReleaseToolBinary,
		ConfigPath:         options.ConfigPath,
		LauncherConfigPath: options.LauncherConfigPath,
		StateDir:           options.StateDir,
	}
	routerConfig, launcherConfig, err := loadAndCrossCheckConfigs(options.Persona, options.ConfigPath, options.LauncherConfigPath)
	if err != nil {
		return err
	}
	auth.CodexHome = routerConfig.CodexHome
	auth.Workspace = routerConfig.Workspace
	auth.Database = routerConfig.Database
	auth.HealthSocket = routerConfig.HealthSocket
	auth.HistorySocket = routerConfig.HistorySocket
	auth.MediaDir = routerConfig.MediaDir
	auth.TelegramConfigPath = routerConfig.TelegramConfigFile
	auth.FeishuConfigPath = routerConfig.FeishuConfigFile
	auth.ControlSocket = launcherConfig.ControlSocket
	auth.CodexBinary = launcherConfig.CodexBinary
	auth.CodexUserConfigSeed = launcherConfig.UserConfigSeed
	auth.CodexRuntimePolicy = launcherConfig.RuntimePolicy
	auth.OwnerPolicy = launcherConfig.OwnerPolicy
	if routerConfig.StateDir != options.StateDir {
		return fmt.Errorf("release state/config mismatch")
	}
	if err := validateCodexPermissionSource(auth.CodexRuntimePolicy, auth.Persona, routerConfig.RuntimeRoots); err != nil {
		return err
	}
	if err := validateCodexUserSeedSource(auth.CodexUserConfigSeed, auth.Persona); err != nil {
		return err
	}
	if err := validateOwnerPolicyRender(auth); err != nil {
		return err
	}
	if auth.RouterSHA256, err = hashRegularExecutable(auth.RouterBinary); err != nil {
		return err
	}
	if auth.LauncherSHA256, err = hashRegularExecutable(auth.LauncherBinary); err != nil {
		return err
	}
	if auth.ReleaseToolSHA256, err = hashRegularExecutable(auth.ReleaseToolBinary); err != nil {
		return err
	}
	if auth.CodexSHA256, err = hashRegularExecutable(auth.CodexBinary); err != nil {
		return err
	}
	if auth.CodexUserConfigSeedSHA256, err = hashProtected(auth.CodexUserConfigSeed); err != nil {
		return err
	}
	if auth.CodexRuntimePolicySHA256, err = hashProtected(auth.CodexRuntimePolicy); err != nil {
		return err
	}
	if auth.SourceManifestSHA256, err = hashProtected(auth.SourceManifest); err != nil {
		return err
	}
	if err := validateSourceManifest(auth.SourceManifest); err != nil {
		return err
	}
	if auth.ConfigSHA256, err = hashProtected(auth.ConfigPath); err != nil {
		return err
	}
	if auth.LauncherConfigSHA256, err = hashProtected(auth.LauncherConfigPath); err != nil {
		return err
	}
	if auth.TelegramConfigPath != "" {
		if auth.TelegramConfigSHA256, err = hashProtected(auth.TelegramConfigPath); err != nil {
			return err
		}
	}
	if auth.FeishuConfigPath != "" {
		if auth.FeishuConfigSHA256, err = hashProtected(auth.FeishuConfigPath); err != nil {
			return err
		}
	}
	if err := validateShape(path, auth); err != nil {
		return err
	}
	if err := checkProtectedInput(auth.ConfigPath); err != nil {
		return fmt.Errorf("router config rejected")
	}
	if err := checkProtectedInput(auth.LauncherConfigPath); err != nil {
		return fmt.Errorf("launcher config rejected")
	}
	raw, err := json.MarshalIndent(auth, "", "  ")
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	defer securefs.Zero(raw)
	return atomicPrivateCreate(path, raw)
}

func CreateApproval(path, authorizationPath, reviewedAuthorizationSHA256, reviewedSourceManifestSHA256 string) error {
	auth, err := LoadAuthorization(authorizationPath)
	if err != nil {
		return err
	}
	if reviewedSourceManifestSHA256 != auth.SourceManifestSHA256 {
		return fmt.Errorf("reviewed source manifest mismatch")
	}
	if path != filepath.Join(filepath.Dir(authorizationPath), "activation-approval.json") {
		return fmt.Errorf("activation approval path rejected")
	}
	digest, err := hashProtected(authorizationPath)
	if err != nil {
		return err
	}
	if digest != reviewedAuthorizationSHA256 {
		return fmt.Errorf("reviewed authorization mismatch")
	}
	approval := Approval{
		SchemaVersion: SchemaVersion, Persona: auth.Persona, ReleaseID: auth.ReleaseID,
		AuthorizationPath: authorizationPath, AuthorizationSHA256: digest,
		ReviewedSourceManifestSHA256: reviewedSourceManifestSHA256,
	}
	raw, err := json.MarshalIndent(approval, "", "  ")
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	defer securefs.Zero(raw)
	return atomicPrivateCreate(path, raw)
}

func LoadApproval(path string) (Approval, Authorization, error) {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return Approval{}, Authorization{}, fmt.Errorf("activation approval rejected")
	}
	defer securefs.Zero(raw)
	var approval Approval
	if strictJSON(raw, &approval) != nil || approval.SchemaVersion != SchemaVersion ||
		!personaPattern.MatchString(approval.Persona) || !releaseIDPattern.MatchString(approval.ReleaseID) ||
		!validDigest(approval.AuthorizationSHA256) || !validDigest(approval.ReviewedSourceManifestSHA256) ||
		path != filepath.Join(filepath.Dir(approval.AuthorizationPath), "activation-approval.json") {
		return Approval{}, Authorization{}, fmt.Errorf("activation approval rejected")
	}
	auth, err := LoadAuthorization(approval.AuthorizationPath)
	if err != nil || auth.Persona != approval.Persona || auth.ReleaseID != approval.ReleaseID ||
		auth.SourceManifestSHA256 != approval.ReviewedSourceManifestSHA256 {
		return Approval{}, Authorization{}, fmt.Errorf("activation approval mismatch")
	}
	digest, err := hashProtected(approval.AuthorizationPath)
	if err != nil || digest != approval.AuthorizationSHA256 {
		return Approval{}, Authorization{}, fmt.Errorf("activation approval mismatch")
	}
	return approval, auth, nil
}

func LoadAuthorization(path string) (Authorization, error) {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return Authorization{}, fmt.Errorf("release authorization rejected")
	}
	defer securefs.Zero(raw)
	var auth Authorization
	if strictJSON(raw, &auth) != nil {
		return Authorization{}, fmt.Errorf("release authorization rejected")
	}
	if err := validateShape(path, auth); err != nil {
		return Authorization{}, err
	}
	if err := verifyHash(auth.RouterBinary, auth.RouterSHA256); err != nil {
		return Authorization{}, fmt.Errorf("release router rejected")
	}
	if err := verifyHash(auth.LauncherBinary, auth.LauncherSHA256); err != nil {
		return Authorization{}, fmt.Errorf("release launcher rejected")
	}
	if err := verifyHash(auth.ReleaseToolBinary, auth.ReleaseToolSHA256); err != nil {
		return Authorization{}, fmt.Errorf("release tool rejected")
	}
	if err := verifyHash(auth.CodexBinary, auth.CodexSHA256); err != nil {
		return Authorization{}, fmt.Errorf("Codex binary rejected")
	}
	for _, pair := range []struct {
		path, digest string
	}{
		{auth.SourceManifest, auth.SourceManifestSHA256},
		{auth.ConfigPath, auth.ConfigSHA256},
		{auth.LauncherConfigPath, auth.LauncherConfigSHA256},
		{auth.TelegramConfigPath, auth.TelegramConfigSHA256},
		{auth.FeishuConfigPath, auth.FeishuConfigSHA256},
		{auth.CodexUserConfigSeed, auth.CodexUserConfigSeedSHA256},
		{auth.CodexRuntimePolicy, auth.CodexRuntimePolicySHA256},
	} {
		if pair.path == "" && pair.digest == "" {
			continue
		}
		actual, err := hashProtected(pair.path)
		if err != nil || actual != pair.digest {
			return Authorization{}, fmt.Errorf("protected release input rejected")
		}
	}
	if err := validateSourceManifest(auth.SourceManifest); err != nil {
		return Authorization{}, fmt.Errorf("release source manifest rejected")
	}
	routerConfig, launcherConfig, err := loadAndCrossCheckConfigs(auth.Persona, auth.ConfigPath, auth.LauncherConfigPath)
	if err != nil || routerConfig.StateDir != auth.StateDir || routerConfig.CodexHome != auth.CodexHome ||
		routerConfig.Database != auth.Database || routerConfig.HealthSocket != auth.HealthSocket ||
		routerConfig.HistorySocket != auth.HistorySocket ||
		routerConfig.MediaDir != auth.MediaDir || routerConfig.Workspace != auth.Workspace ||
		routerConfig.TelegramConfigFile != auth.TelegramConfigPath ||
		routerConfig.FeishuConfigFile != auth.FeishuConfigPath ||
		launcherConfig.ControlSocket != auth.ControlSocket ||
		launcherConfig.CodexBinary != auth.CodexBinary ||
		launcherConfig.UserConfigSeed != auth.CodexUserConfigSeed ||
		launcherConfig.RuntimePolicy != auth.CodexRuntimePolicy ||
		launcherConfig.OwnerPolicy != auth.OwnerPolicy {
		return Authorization{}, fmt.Errorf("release configuration drift rejected")
	}
	if err := validateCodexPermissionSource(auth.CodexRuntimePolicy, auth.Persona, routerConfig.RuntimeRoots); err != nil {
		return Authorization{}, err
	}
	if err := validateCodexUserSeedSource(auth.CodexUserConfigSeed, auth.Persona); err != nil {
		return Authorization{}, err
	}
	if err := validateOwnerPolicyRender(auth); err != nil {
		return Authorization{}, err
	}
	return auth, nil
}

func AuthorizeInvocation(approvalPath, executable, configPath, action string) error {
	if approvalPath == "" || executable == "" || configPath == "" ||
		action != "serve" && action != "reconcile" {
		return fmt.Errorf("release invocation rejected")
	}
	_, auth, err := LoadApproval(approvalPath)
	if err != nil {
		return err
	}
	actual, err := filepath.Abs(executable)
	if err != nil {
		return fmt.Errorf("release executable rejected")
	}
	actual, err = filepath.EvalSymlinks(actual)
	if err != nil || actual != auth.RouterBinary || configPath != auth.ConfigPath {
		return fmt.Errorf("release invocation rejected")
	}
	active, err := securefs.LoadPrivate(filepath.Join(auth.CodexHome, "config.toml"))
	if err != nil {
		return fmt.Errorf("active Codex config rejected")
	}
	defer securefs.Zero(active)
	cleaned, changed, err := launcher.StripManagedConfig(active)
	if err != nil {
		return fmt.Errorf("active Codex config rejected")
	}
	securefs.Zero(cleaned)
	if changed {
		return fmt.Errorf("active Codex config rejected")
	}
	return nil
}

func AuthorizeLauncher(approvalPath, executable, configPath string) error {
	if approvalPath == "" || executable == "" || configPath == "" {
		return fmt.Errorf("release launcher invocation rejected")
	}
	_, auth, err := LoadApproval(approvalPath)
	if err != nil {
		return err
	}
	actual, err := filepath.Abs(executable)
	if err != nil {
		return fmt.Errorf("release launcher executable rejected")
	}
	actual, err = filepath.EvalSymlinks(actual)
	if err != nil || actual != auth.LauncherBinary || configPath != auth.LauncherConfigPath {
		return fmt.Errorf("release launcher invocation rejected")
	}
	return nil
}

func AuthorizeCandidate(marker string, explicit bool) error {
	if !explicit || !filepath.IsAbs(marker) || filepath.Base(marker) != "CANDIDATE_NOT_DEPLOYABLE" {
		return fmt.Errorf("candidate gate closed")
	}
	info, err := os.Lstat(marker)
	if err != nil || !info.Mode().IsRegular() || info.Mode()&os.ModeSymlink != 0 {
		return fmt.Errorf("candidate marker rejected")
	}
	raw, err := os.ReadFile(marker)
	if err != nil || !strings.Contains(string(raw), "blocks LaunchAgent preflight") {
		return fmt.Errorf("candidate marker rejected")
	}
	return nil
}

func validateShape(path string, auth Authorization) error {
	if auth.SchemaVersion != SchemaVersion || !personaPattern.MatchString(auth.Persona) ||
		!releaseIDPattern.MatchString(auth.ReleaseID) ||
		!validDigest(auth.SourceManifestSHA256) || !validDigest(auth.RouterSHA256) ||
		!validDigest(auth.LauncherSHA256) || !validDigest(auth.ReleaseToolSHA256) ||
		!validDigest(auth.ConfigSHA256) || !validDigest(auth.LauncherConfigSHA256) ||
		!validOptionalDigest(auth.TelegramConfigPath, auth.TelegramConfigSHA256) ||
		!validOptionalDigest(auth.FeishuConfigPath, auth.FeishuConfigSHA256) ||
		!validDigest(auth.CodexSHA256) ||
		!validDigest(auth.CodexUserConfigSeedSHA256) || !validDigest(auth.CodexRuntimePolicySHA256) {
		return fmt.Errorf("release authorization rejected")
	}
	if !filepath.IsAbs(path) || filepath.Clean(path) != path ||
		filepath.Base(path) != "release-authorization.json" {
		return fmt.Errorf("release authorization path rejected")
	}
	releaseDir := filepath.Dir(path)
	if filepath.Base(releaseDir) != auth.ReleaseID {
		return fmt.Errorf("release directory rejected")
	}
	controlRoot, err := canonicalReleaseRoot()
	if err != nil || releaseDir != filepath.Join(controlRoot, auth.Persona, auth.ReleaseID) {
		return fmt.Errorf("release control root rejected")
	}
	info, err := os.Lstat(releaseDir)
	if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 || info.Mode().Perm() != 0700 {
		return fmt.Errorf("release directory rejected")
	}
	if err := securefs.CheckNoSymlinkAncestors(filepath.Dir(releaseDir)); err != nil {
		return fmt.Errorf("release ancestor rejected")
	}
	binDir := filepath.Join(releaseDir, "bin")
	for _, binary := range []string{auth.RouterBinary, auth.LauncherBinary, auth.ReleaseToolBinary} {
		if !filepath.IsAbs(binary) || filepath.Clean(binary) != binary || filepath.Dir(binary) != binDir {
			return fmt.Errorf("release binary path rejected")
		}
	}
	for _, protected := range []string{auth.ConfigPath, auth.LauncherConfigPath} {
		if !filepath.IsAbs(protected) || filepath.Clean(protected) != protected {
			return fmt.Errorf("release config path rejected")
		}
	}
	if !filepath.IsAbs(auth.StateDir) || filepath.Clean(auth.StateDir) != auth.StateDir {
		return fmt.Errorf("release state path rejected")
	}
	home, err := canonicalHome()
	if err != nil {
		return fmt.Errorf("release home rejected")
	}
	if auth.StateDir != filepath.Join(home, ".codex-router", "state", "personas", auth.Persona) ||
		auth.CodexHome != filepath.Join(home, ".codex-homes", auth.Persona) {
		return fmt.Errorf("release persona boundary rejected")
	}
	if auth.Database != filepath.Join(auth.StateDir, "router.sqlite3") ||
		auth.HealthSocket != filepath.Join(auth.StateDir, "health.sock") ||
		!within(auth.StateDir, auth.MediaDir) {
		return fmt.Errorf("release state components rejected")
	}
	if auth.HistorySocket != filepath.Join(home, ".codex-router", "interfaces", "main-history", auth.Persona, "history.sock") {
		return fmt.Errorf("release history interface rejected")
	}
	secretsRoot := filepath.Join(home, ".codex-router", "secrets", auth.Persona)
	if !within(secretsRoot, auth.ConfigPath) || !within(secretsRoot, auth.LauncherConfigPath) {
		return fmt.Errorf("release config control root rejected")
	}
	codexConfigRoot := filepath.Join(secretsRoot, "codex-config")
	if auth.CodexUserConfigSeed != filepath.Join(codexConfigRoot, auth.ReleaseID+".user-seed.toml") ||
		auth.CodexRuntimePolicy != filepath.Join(codexConfigRoot, auth.ReleaseID+".runtime-policy.toml") {
		return fmt.Errorf("release Codex config source rejected")
	}
	ownerPolicyRoot := filepath.Join(home, ".codex-owner-policy")
	personaPolicyRoot := filepath.Join(ownerPolicyRoot, auth.Persona)
	if auth.OwnerPolicy != filepath.Join(personaPolicyRoot, "applied-roots.txt") {
		return fmt.Errorf("release owner policy source rejected")
	}
	if err := securefs.CheckPrivateFile(auth.OwnerPolicy, false); err != nil {
		return fmt.Errorf("release owner policy source rejected")
	}
	if err := securefs.CheckPrivateFile(
		filepath.Join(personaPolicyRoot, "applied-readable-roots.txt"), false,
	); err != nil {
		return fmt.Errorf("release readable policy source rejected")
	}
	for _, dir := range []string{
		filepath.Join(home, ".codex-router"),
		filepath.Join(home, ".codex-router", "bin"),
		filepath.Join(home, ".codex-router", "releases"),
		filepath.Join(home, ".codex-router", "releases", auth.Persona),
		filepath.Join(home, ".codex-router", "interfaces"),
		filepath.Join(home, ".codex-router", "interfaces", "main-history"),
		filepath.Join(home, ".codex-router", "interfaces", "main-history", auth.Persona),
		releaseDir,
		binDir,
		filepath.Join(home, ".codex-router", "secrets"),
		secretsRoot,
		codexConfigRoot,
		ownerPolicyRoot,
		personaPolicyRoot,
		auth.StateDir,
		auth.CodexHome,
	} {
		info, err := os.Lstat(dir)
		if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 || info.Mode().Perm() != 0700 {
			return fmt.Errorf("release protected directory rejected")
		}
	}
	if auth.SourceManifest != filepath.Join(releaseDir, "source-manifest.sha256") {
		return fmt.Errorf("release source manifest rejected")
	}
	return nil
}

func validDigest(value string) bool {
	if len(value) != sha256.Size*2 {
		return false
	}
	_, err := hex.DecodeString(value)
	return err == nil && value == strings.ToLower(value)
}

func validOptionalDigest(path, digest string) bool {
	return path == "" && digest == "" || path != "" && validDigest(digest)
}

func hashRegularExecutable(path string) (string, error) {
	if !filepath.IsAbs(path) || filepath.Clean(path) != path {
		return "", fmt.Errorf("release executable path rejected")
	}
	if err := securefs.CheckNoSymlinkAncestors(filepath.Dir(path)); err != nil {
		return "", fmt.Errorf("release executable ancestor rejected")
	}
	fd, err := syscall.Open(path, syscall.O_RDONLY|syscall.O_CLOEXEC|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return "", fmt.Errorf("release executable rejected")
	}
	file := os.NewFile(uintptr(fd), path)
	defer file.Close()
	before, err := file.Stat()
	if err != nil || !before.Mode().IsRegular() || before.Mode().Perm()&0022 != 0 ||
		before.Mode().Perm()&0111 == 0 {
		return "", fmt.Errorf("release executable rejected")
	}
	hash := sha256.New()
	written, err := io.Copy(hash, file)
	if err != nil {
		return "", fmt.Errorf("release executable rejected")
	}
	after, err := file.Stat()
	if err != nil || !os.SameFile(before, after) || before.Size() != after.Size() || written != after.Size() {
		return "", fmt.Errorf("release executable rejected")
	}
	return hex.EncodeToString(hash.Sum(nil)), nil
}

func verifyHash(path, expected string) error {
	actual, err := hashRegularExecutable(path)
	if err != nil || actual != expected {
		return fmt.Errorf("release hash mismatch")
	}
	return nil
}

func checkProtectedInput(path string) error {
	return securefs.CheckPrivateFile(path, false)
}

func atomicPrivateCreate(path string, data []byte) error {
	if err := securefs.EnsurePrivateDir(filepath.Dir(path)); err != nil {
		return err
	}
	temp, err := os.CreateTemp(filepath.Dir(path), ".create-*")
	if err != nil {
		return err
	}
	tempPath := temp.Name()
	defer os.Remove(tempPath)
	if err := temp.Chmod(0600); err != nil {
		temp.Close()
		return err
	}
	if _, err := temp.Write(data); err != nil {
		temp.Close()
		return err
	}
	if err := temp.Sync(); err != nil {
		temp.Close()
		return err
	}
	if err := temp.Close(); err != nil {
		return err
	}
	if err := os.Link(tempPath, path); err != nil {
		return fmt.Errorf("protected create rejected")
	}
	return nil
}

func hashProtected(path string) (string, error) {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(raw)
	securefs.Zero(raw)
	return hex.EncodeToString(sum[:]), nil
}

func validateOwnerPolicyRender(auth Authorization) error {
	home, err := canonicalHome()
	if err != nil {
		return fmt.Errorf("owner policy render rejected")
	}
	rendered, err := ownerpolicy.RenderFiles(
		auth.CodexRuntimePolicy, auth.OwnerPolicy,
		filepath.Join(filepath.Dir(auth.OwnerPolicy), "applied-readable-roots.txt"),
		home, filepath.Dir(auth.OwnerPolicy),
	)
	if err != nil {
		return fmt.Errorf("owner policy render rejected")
	}
	securefs.Zero(rendered)
	return nil
}

func validateSourceManifest(path string) error {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return fmt.Errorf("source manifest rejected")
	}
	defer securefs.Zero(raw)
	seen := map[string]bool{}
	lines := strings.Split(strings.TrimSpace(string(raw)), "\n")
	if len(lines) == 0 {
		return fmt.Errorf("source manifest rejected")
	}
	for _, line := range lines {
		fields := strings.Fields(line)
		if len(fields) != 2 || !validDigest(fields[0]) {
			return fmt.Errorf("source manifest rejected")
		}
		name := strings.TrimPrefix(fields[1], "./")
		if name == "" || filepath.IsAbs(name) || filepath.Clean(name) != name ||
			name == ".." || strings.HasPrefix(name, ".."+string(filepath.Separator)) || seen[name] {
			return fmt.Errorf("source manifest rejected")
		}
		seen[name] = true
	}
	return nil
}

func validateCodexPermissionSource(path, persona string, expectedRoots []string) error {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return fmt.Errorf("Codex permission config rejected")
	}
	defer securefs.Zero(raw)
	required := map[string]string{
		"default_permissions":                                       `"persona-standard"`,
		"features.network_proxy.enabled":                            "true",
		"features.network_proxy.domains":                            "{}",
		"permissions.persona-standard.network.enabled":              "false",
		"permissions.persona-networked.extends":                     `"persona-standard"`,
		"permissions.persona-networked.network.enabled":             "true",
		"permissions.persona-networked.network.allow_local_binding": "false",
		`permissions.persona-networked.network.domains."*"`:         `"allow"`,
	}
	if len(expectedRoots) != 3 {
		return fmt.Errorf("Codex permission config rejected")
	}
	for _, root := range expectedRoots {
		required[`permissions.persona-standard.workspace_roots."`+root+`"`] = "true"
	}
	required[`permissions.persona-standard.extends`] = `":workspace"`
	required[`permissions.persona-standard.filesystem.":root"`] = `"deny"`
	required[`permissions.persona-standard.filesystem.":minimal"`] = `"read"`
	home, err := canonicalHome()
	if err != nil {
		return fmt.Errorf("Codex permission config rejected")
	}
	required[`permissions.persona-standard.filesystem."`+filepath.Join(
		home, ".codex-homes", persona, "plugins", "cache",
	)+`"`] = `"read"`
	required[`projects."`+expectedRoots[0]+`".trust_level`] = `"trusted"`
	for _, rule := range toolchain.FilesystemRules(home) {
		required[`permissions.persona-standard.filesystem."`+rule.Path+`"`] = `"` + rule.Access + `"`
	}
	seen := make(map[string]string, len(required))
	section := ""
	allowedPermissionSections := map[string]bool{
		"permissions.persona-standard":                  true,
		"permissions.persona-standard.workspace_roots":  true,
		"permissions.persona-standard.filesystem":       true,
		"permissions.persona-standard.network":          true,
		"permissions.persona-networked":                 true,
		"permissions.persona-networked.network":         true,
		"permissions.persona-networked.network.domains": true,
	}
	allowedProjectSection := `projects."` + expectedRoots[0] + `"`
	for _, rawLine := range strings.Split(string(raw), "\n") {
		line := strings.TrimSpace(rawLine)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		if strings.HasPrefix(line, "[") && strings.HasSuffix(line, "]") {
			section = strings.TrimSpace(strings.TrimSuffix(strings.TrimPrefix(line, "["), "]"))
			if strings.HasPrefix(section, "permissions.") && !allowedPermissionSections[section] {
				return fmt.Errorf("Codex permission config rejected")
			}
			if section != "features.network_proxy" && !allowedPermissionSections[section] &&
				section != allowedProjectSection {
				return fmt.Errorf("Codex permission config rejected")
			}
			continue
		}
		separator := strings.IndexByte(line, '=')
		if separator < 1 {
			continue
		}
		key := strings.TrimSpace(line[:separator])
		fullKey := key
		if section != "" {
			fullKey = section + "." + key
		}
		value := strings.TrimSpace(line[separator+1:])
		expected, requiredKey := required[fullKey]
		if !requiredKey {
			if key == "description" &&
				(section == "permissions.persona-standard" || section == "permissions.persona-networked") {
				continue
			}
			return fmt.Errorf("Codex permission config rejected")
		}
		if _, duplicate := seen[fullKey]; duplicate {
			return fmt.Errorf("Codex permission config rejected")
		}
		if value != expected {
			return fmt.Errorf("Codex permission config rejected")
		}
		seen[fullKey] = value
	}
	if len(seen) != len(required) {
		return fmt.Errorf("Codex permission config rejected")
	}
	return nil
}

func validateCodexUserSeedSource(path, persona string) error {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return fmt.Errorf("Codex user config seed rejected")
	}
	defer securefs.Zero(raw)
	home, err := canonicalHome()
	if err != nil {
		return fmt.Errorf("Codex user config seed rejected")
	}
	required := map[string]string{
		"cli_auth_credentials_store": `"file"`,
		"approval_policy":            `"on-request"`,
		"approvals_reviewer":         `"user"`,
		"web_search":                 `"live"`,
		"service_tier":               `"default"`,
		"analytics.enabled":          "false",
	}
	if persona == testerPersona {
		required["features.memories"] = "false"
		required["memories.generate_memories"] = "false"
		required["memories.use_memories"] = "false"
	} else {
		required["features.memories"] = "true"
		required["memories.generate_memories"] = "true"
		required["memories.use_memories"] = "true"
		required["marketplaces.openai-primary-runtime.source_type"] = `"local"`
		required["marketplaces.openai-primary-runtime.source"] = `"` + filepath.Join(home, ".cache", "codex-runtimes", "codex-primary-runtime", "plugins", "openai-primary-runtime") + `"`
		required[`plugins."pdf@openai-primary-runtime".enabled`] = "true"
		required[`plugins."presentations@openai-primary-runtime".enabled`] = "true"
	}
	seen := make(map[string]bool, len(required))
	section := ""
	for _, rawLine := range strings.Split(string(raw), "\n") {
		line := strings.TrimSpace(rawLine)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		if strings.HasPrefix(line, "[") && strings.HasSuffix(line, "]") {
			testerSection := strings.TrimSpace(strings.Trim(line, "[]"))
			if persona == testerPersona &&
				(testerSection == "marketplaces" || strings.HasPrefix(testerSection, "marketplaces.") ||
					testerSection == "plugins" || strings.HasPrefix(testerSection, "plugins.")) {
				return fmt.Errorf("Codex user config seed rejected")
			}
			section = strings.TrimSpace(strings.TrimSuffix(strings.TrimPrefix(line, "["), "]"))
			if strings.HasPrefix(section, "permissions.") || strings.HasPrefix(section, "projects.") ||
				section == "features.network_proxy" {
				return fmt.Errorf("Codex user config seed rejected")
			}
			continue
		}
		separator := strings.IndexByte(line, '=')
		if separator < 1 {
			continue
		}
		key := strings.TrimSpace(line[:separator])
		fullKey := key
		if section != "" {
			fullKey = section + "." + key
		}
		if persona == testerPersona &&
			(fullKey == "marketplaces" || strings.HasPrefix(fullKey, "marketplaces.") ||
				fullKey == "plugins" || strings.HasPrefix(fullKey, "plugins.")) {
			return fmt.Errorf("Codex user config seed rejected")
		}
		if section == "" && key == "default_permissions" {
			return fmt.Errorf("Codex user config seed rejected")
		}
		expected, ok := required[fullKey]
		if !ok {
			continue
		}
		if seen[fullKey] || strings.TrimSpace(line[separator+1:]) != expected {
			return fmt.Errorf("Codex user config seed rejected")
		}
		seen[fullKey] = true
	}
	if len(seen) != len(required) {
		return fmt.Errorf("Codex user config seed rejected")
	}
	return nil
}

type routerConfig struct {
	Persona            string   `json:"persona"`
	ProtectedMainTitle string   `json:"protected_main_title"`
	StateDir           string   `json:"state_dir"`
	Database           string   `json:"database"`
	HealthSocket       string   `json:"health_socket"`
	HistorySocket      string   `json:"main_history_socket"`
	MediaDir           string   `json:"media_dir"`
	CodexHome          string   `json:"codex_home"`
	Workspace          string   `json:"workspace"`
	DefaultMainModel   string   `json:"default_main_model"`
	DefaultMainEffort  string   `json:"default_main_effort"`
	DefaultMainTier    string   `json:"default_main_service_tier"`
	PermissionProfile  string   `json:"permission_profile"`
	MainApproval       string   `json:"main_approval_policy"`
	PlatformApproval   string   `json:"platform_approval_policy"`
	RuntimeRoots       []string `json:"runtime_roots"`
	PlatformMode       string   `json:"platform_mode"`
	TelegramConfigFile string   `json:"telegram_config_file"`
	FeishuConfigFile   string   `json:"feishu_config_file"`
}

type launcherConfig struct {
	CodexBinary    string `json:"codex_binary"`
	UnixHome       string `json:"unix_home"`
	CodexHome      string `json:"codex_home"`
	Workspace      string `json:"workspace"`
	ControlSocket  string `json:"control_socket"`
	UserConfigSeed string `json:"codex_user_config_seed_source"`
	RuntimePolicy  string `json:"codex_runtime_policy_source"`
	OwnerPolicy    string `json:"owner_policy_source"`
}

func loadAndCrossCheckConfigs(persona, routerPath, launcherPath string) (routerConfig, launcherConfig, error) {
	var router routerConfig
	var launcher launcherConfig
	for _, item := range []struct {
		path   string
		target any
	}{{routerPath, &router}, {launcherPath, &launcher}} {
		raw, err := securefs.LoadPrivate(item.path)
		if err != nil {
			return routerConfig{}, launcherConfig{}, fmt.Errorf("release config rejected")
		}
		err = json.Unmarshal(raw, item.target)
		securefs.Zero(raw)
		if err != nil {
			return routerConfig{}, launcherConfig{}, fmt.Errorf("release config rejected")
		}
	}
	home, err := canonicalHome()
	if err != nil || router.Persona != persona || router.StateDir == "" ||
		!maincontrol.ValidProtectedMainTitle(router.ProtectedMainTitle) ||
		router.Database == "" || router.HealthSocket == "" || router.HistorySocket == "" || router.MediaDir == "" ||
		router.CodexHome == "" || router.Workspace == "" || launcher.CodexBinary == "" ||
		launcher.UnixHome != home || launcher.CodexHome != router.CodexHome ||
		launcher.Workspace != router.Workspace ||
		router.HistorySocket != filepath.Join(home, ".codex-router", "interfaces", "main-history", persona, "history.sock") ||
		!codexapp.ValidMainExecutionDefaults(router.DefaultMainModel, router.DefaultMainEffort, router.DefaultMainTier) ||
		!codexapp.ValidPermissionContract(router.PermissionProfile, router.MainApproval, router.PlatformApproval) ||
		launcher.ControlSocket != filepath.Join(router.CodexHome, "app-server-control", "app-server-control.sock") ||
		launcher.UserConfigSeed == "" || launcher.RuntimePolicy == "" ||
		launcher.OwnerPolicy != filepath.Join(home, ".codex-owner-policy", persona, "applied-roots.txt") {
		return routerConfig{}, launcherConfig{}, fmt.Errorf("release config mismatch")
	}
	if err := securefs.CheckPrivateFile(launcher.OwnerPolicy, false); err != nil {
		return routerConfig{}, launcherConfig{}, fmt.Errorf("release owner policy rejected")
	}
	codexBinRoot := filepath.Join(home, ".codex-router", "bin")
	if !within(codexBinRoot, launcher.CodexBinary) ||
		!strings.HasPrefix(filepath.Base(launcher.CodexBinary), "codex-") {
		return routerConfig{}, launcherConfig{}, fmt.Errorf("release Codex binary escaped canonical bin")
	}
	codexSpace := filepath.Join(home, "Desktop", "CodexSpace")
	rel, err := filepath.Rel(codexSpace, router.Workspace)
	if err != nil || rel == "." || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return routerConfig{}, launcherConfig{}, fmt.Errorf("release workspace escaped CodexSpace")
	}
	privateName := strings.Split(rel, string(filepath.Separator))[0]
	expected := privateWorkspacePrefix(persona)
	if privateName != expected && !strings.HasPrefix(privateName, expected+"_") {
		return routerConfig{}, launcherConfig{}, fmt.Errorf("release workspace/persona mismatch")
	}
	privateRoot := filepath.Join(codexSpace, privateName)
	publicInbox := filepath.Join(codexSpace, "Public_Inbox")
	publicTools := filepath.Join(codexSpace, "Public_Tools")
	if !codexapp.ValidStandardRuntimeRoots(router.Workspace, router.RuntimeRoots) {
		return routerConfig{}, launcherConfig{}, fmt.Errorf("release runtime roots mismatch")
	}
	for _, dir := range []string{codexSpace, privateRoot, router.Workspace, publicInbox, publicTools} {
		info, err := os.Lstat(dir)
		if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 || info.Mode().Perm()&0022 != 0 ||
			securefs.CheckNoSymlinkAncestors(filepath.Dir(dir)) != nil {
			return routerConfig{}, launcherConfig{}, fmt.Errorf("release workspace rejected")
		}
	}
	if err := validateTransitiveConfigPaths(home, persona, router); err != nil {
		return routerConfig{}, launcherConfig{}, err
	}
	return router, launcher, nil
}
func personaTitle(persona string) string {
	parts := strings.FieldsFunc(persona, func(r rune) bool { return r == '-' || r == '_' })
	for index, part := range parts {
		if part != "" {
			parts[index] = strings.ToUpper(part[:1]) + part[1:]
		}
	}
	return strings.Join(parts, "")
}

func privateWorkspacePrefix(persona string) string {
	if persona == testerPersona {
		return "Private_Tester"
	}
	return "Private_" + personaTitle(persona)
}

type telegramConfig struct {
	TokenFile      string `json:"token_file"`
	CheckpointFile string `json:"checkpoint_file"`
}

type feishuConfig struct {
	AppIDFile     string `json:"app_id_file"`
	AppSecretFile string `json:"app_secret_file"`
}

func validateTransitiveConfigPaths(home, persona string, router routerConfig) error {
	if !validReleasePlatformMode(router.PlatformMode,
		router.TelegramConfigFile, router.FeishuConfigFile) {
		return fmt.Errorf("release platform config missing")
	}
	secretsRoot := filepath.Join(home, ".codex-router", "secrets", persona)
	if router.TelegramConfigFile != "" {
		if !within(secretsRoot, router.TelegramConfigFile) {
			return fmt.Errorf("Telegram config escaped persona secrets")
		}
		var telegram telegramConfig
		if err := loadJSONPrivate(router.TelegramConfigFile, &telegram); err != nil ||
			!within(secretsRoot, telegram.TokenFile) ||
			!within(router.StateDir, telegram.CheckpointFile) ||
			securefs.CheckPrivateFile(telegram.TokenFile, false) != nil {
			return fmt.Errorf("Telegram transitive config rejected")
		}
	}
	if router.FeishuConfigFile != "" {
		if !within(secretsRoot, router.FeishuConfigFile) {
			return fmt.Errorf("Feishu config escaped persona secrets")
		}
		var feishu feishuConfig
		if err := loadJSONPrivate(router.FeishuConfigFile, &feishu); err != nil ||
			!within(secretsRoot, feishu.AppIDFile) || !within(secretsRoot, feishu.AppSecretFile) ||
			securefs.CheckPrivateFile(feishu.AppIDFile, false) != nil ||
			securefs.CheckPrivateFile(feishu.AppSecretFile, false) != nil {
			return fmt.Errorf("Feishu transitive config rejected")
		}
	}
	return nil
}

func validReleasePlatformMode(mode, telegram, feishu string) bool {
	switch mode {
	case "":
		// An omitted field is the legacy bridged shape and must retain at
		// least one adapter configuration.
		return telegram != "" || feishu != ""
	case "bridged":
		return telegram != "" || feishu != ""
	case "gui-only":
		return telegram == "" && feishu == ""
	default:
		return false
	}
}

func loadJSONPrivate(path string, target any) error {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return err
	}
	defer securefs.Zero(raw)
	return json.Unmarshal(raw, target)
}

func strictJSON(raw []byte, target any) error {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		return err
	}
	if decoder.Decode(&struct{}{}) != io.EOF {
		return fmt.Errorf("trailing JSON")
	}
	return nil
}

func canonicalHome() (string, error) {
	if canonicalHomeOverride != "" {
		return canonicalHomeOverride, nil
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	return filepath.EvalSymlinks(home)
}

func canonicalReleaseRoot() (string, error) {
	home, err := canonicalHome()
	if err != nil {
		return "", err
	}
	return filepath.Join(home, ".codex-router", "releases"), nil
}

type Materialized struct {
	RouterPath, AppServerPath string
}

// InstallAppServerLaunchAgent refreshes only the dynamic, owner-policy-bound
// app-server argument vector while both services are stopped. The Router plist
// and release authorization remain immutable.
func InstallAppServerLaunchAgent(approvalPath string) error {
	_, auth, err := LoadApproval(approvalPath)
	if err != nil {
		return err
	}
	home, err := canonicalHome()
	if err != nil {
		return fmt.Errorf("canonical home rejected")
	}
	label := "com.owner.codex.appserver." + auth.Persona
	raw, err := renderAppServerPlist(label, auth, home)
	if err != nil {
		return err
	}
	target := filepath.Join(home, "Library", "LaunchAgents", label+".plist")
	if err := atomicLaunchAgentWrite(target, raw); err != nil {
		return fmt.Errorf("app-server LaunchAgent install rejected")
	}
	return Preflight(approvalPath, Materialized{
		RouterPath:    filepath.Join(home, "Library", "LaunchAgents", "com.owner.codex.router."+auth.Persona+".plist"),
		AppServerPath: target,
	}, auth.Persona)
}

func atomicLaunchAgentWrite(target string, raw []byte) error {
	parent := filepath.Dir(target)
	info, err := os.Lstat(parent)
	if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 || info.Mode().Perm()&0022 != 0 ||
		securefs.CheckNoSymlinkAncestors(parent) != nil {
		return fmt.Errorf("LaunchAgent parent rejected")
	}
	existing, err := os.Lstat(target)
	if err != nil || !existing.Mode().IsRegular() || existing.Mode()&os.ModeSymlink != 0 || existing.Mode().Perm() != 0600 {
		return fmt.Errorf("installed LaunchAgent rejected")
	}
	temp, err := os.CreateTemp(parent, ".appserver-policy-*")
	if err != nil {
		return err
	}
	tempPath := temp.Name()
	defer os.Remove(tempPath)
	if err := temp.Chmod(0600); err != nil {
		temp.Close()
		return err
	}
	if _, err := temp.Write(raw); err != nil {
		temp.Close()
		return err
	}
	if err := temp.Sync(); err != nil {
		temp.Close()
		return err
	}
	if err := temp.Close(); err != nil {
		return err
	}
	return os.Rename(tempPath, target)
}

func Materialize(approvalPath, outputDir, labelSuffix string) (Materialized, error) {
	_, auth, err := LoadApproval(approvalPath)
	if err != nil {
		return Materialized{}, err
	}
	if labelSuffix != auth.Persona {
		return Materialized{}, fmt.Errorf("LaunchAgent label rejected")
	}
	if err := securefs.EnsurePrivateDir(outputDir); err != nil {
		return Materialized{}, fmt.Errorf("LaunchAgent output directory rejected")
	}
	releaseDir := filepath.Dir(approvalPath)
	if outputDir != filepath.Join(releaseDir, "launchd") {
		return Materialized{}, fmt.Errorf("LaunchAgent output escaped release")
	}
	routerPath := filepath.Join(outputDir, "com.owner.codex.router."+labelSuffix+".plist")
	appPath := filepath.Join(outputDir, "com.owner.codex.appserver."+labelSuffix+".plist")
	for _, target := range []string{routerPath, appPath} {
		if _, err := os.Lstat(target); !os.IsNotExist(err) {
			return Materialized{}, fmt.Errorf("LaunchAgent output already exists")
		}
	}
	routerRaw := renderPlist("com.owner.codex.router."+labelSuffix, []string{
		auth.RouterBinary, "--action", "serve", "--config", auth.ConfigPath,
		"--release-approval", approvalPath,
	})
	home, err := canonicalHome()
	if err != nil {
		return Materialized{}, fmt.Errorf("canonical home rejected")
	}
	appRaw, err := renderAppServerPlist("com.owner.codex.appserver."+labelSuffix, auth, home)
	if err != nil {
		return Materialized{}, err
	}
	if err := securefs.AtomicPrivateWrite(routerPath, routerRaw); err != nil {
		return Materialized{}, err
	}
	if err := securefs.AtomicPrivateWrite(appPath, appRaw); err != nil {
		_ = os.Remove(routerPath)
		return Materialized{}, err
	}
	result := Materialized{RouterPath: routerPath, AppServerPath: appPath}
	if err := Preflight(approvalPath, result, labelSuffix); err != nil {
		_ = os.Remove(routerPath)
		_ = os.Remove(appPath)
		return Materialized{}, err
	}
	return result, nil
}

func Preflight(approvalPath string, materialized Materialized, labelSuffix string) error {
	_, auth, err := LoadApproval(approvalPath)
	if err != nil {
		return err
	}
	if labelSuffix != auth.Persona {
		return fmt.Errorf("LaunchAgent label rejected")
	}
	expectedRouter := renderPlist("com.owner.codex.router."+labelSuffix, []string{
		auth.RouterBinary, "--action", "serve", "--config", auth.ConfigPath,
		"--release-approval", approvalPath,
	})
	releaseDir := filepath.Dir(approvalPath)
	staged := Materialized{
		RouterPath:    filepath.Join(releaseDir, "launchd", "com.owner.codex.router."+labelSuffix+".plist"),
		AppServerPath: filepath.Join(releaseDir, "launchd", "com.owner.codex.appserver."+labelSuffix+".plist"),
	}
	home, homeErr := canonicalHome()
	if homeErr != nil {
		return fmt.Errorf("canonical home rejected")
	}
	expectedApp, err := renderAppServerPlist("com.owner.codex.appserver."+labelSuffix, auth, home)
	if err != nil {
		return fmt.Errorf("materialized LaunchAgent rejected")
	}
	installed := Materialized{
		RouterPath:    filepath.Join(home, "Library", "LaunchAgents", "com.owner.codex.router."+labelSuffix+".plist"),
		AppServerPath: filepath.Join(home, "Library", "LaunchAgents", "com.owner.codex.appserver."+labelSuffix+".plist"),
	}
	if materialized != staged && materialized != installed {
		return fmt.Errorf("LaunchAgent pair path rejected")
	}
	for _, pair := range []struct {
		path string
		want []byte
	}{{materialized.RouterPath, expectedRouter}, {materialized.AppServerPath, expectedApp}} {
		raw, err := loadProtectedPlist(pair.path)
		if err != nil {
			return fmt.Errorf("materialized LaunchAgent rejected")
		}
		equal := bytes.Equal(raw, pair.want)
		securefs.Zero(raw)
		if !equal {
			return fmt.Errorf("materialized LaunchAgent shape rejected")
		}
	}
	return nil
}

func loadProtectedPlist(path string) ([]byte, error) {
	if !filepath.IsAbs(path) || filepath.Clean(path) != path ||
		securefs.CheckNoSymlinkAncestors(filepath.Dir(path)) != nil {
		return nil, fmt.Errorf("LaunchAgent path rejected")
	}
	parent, err := os.Lstat(filepath.Dir(path))
	if err != nil || !parent.IsDir() || parent.Mode()&os.ModeSymlink != 0 || parent.Mode().Perm()&0022 != 0 {
		return nil, fmt.Errorf("LaunchAgent parent rejected")
	}
	fd, err := syscall.Open(path, syscall.O_RDONLY|syscall.O_CLOEXEC|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return nil, fmt.Errorf("LaunchAgent open rejected")
	}
	file := os.NewFile(uintptr(fd), path)
	defer file.Close()
	before, err := file.Stat()
	if err != nil || !before.Mode().IsRegular() || before.Mode().Perm() != 0600 || before.Size() > 64<<10 {
		return nil, fmt.Errorf("LaunchAgent file rejected")
	}
	raw, err := io.ReadAll(io.LimitReader(file, (64<<10)+1))
	if err != nil || len(raw) > 64<<10 {
		securefs.Zero(raw)
		return nil, fmt.Errorf("LaunchAgent read rejected")
	}
	after, err := file.Stat()
	if err != nil || !os.SameFile(before, after) || before.Size() != after.Size() ||
		int64(len(raw)) != after.Size() {
		securefs.Zero(raw)
		return nil, fmt.Errorf("LaunchAgent changed during read")
	}
	return raw, nil
}

func renderPlist(label string, args []string) []byte {
	return renderPlistWithWorkingDirectory(label, args, "")
}

func renderAppServerPlist(label string, auth Authorization, home string) ([]byte, error) {
	overrides, err := launcher.RuntimeOverrides(launcher.Plan{
		RuntimePolicySource: auth.CodexRuntimePolicy,
		OwnerPolicy:         auth.OwnerPolicy,
		ReadablePolicy:      filepath.Join(filepath.Dir(auth.OwnerPolicy), "applied-readable-roots.txt"),
		UnixHome:            home,
		PolicyRoot:          filepath.Dir(auth.OwnerPolicy),
	})
	if err != nil {
		return nil, fmt.Errorf("app-server runtime policy rejected")
	}
	args := []string{
		"/usr/bin/env", "-i",
	}
	args = append(args, toolchain.Environment(home, auth.CodexHome)...)
	args = append(args, auth.CodexBinary, "app-server")
	for _, override := range overrides {
		args = append(args, "-c", override)
	}
	args = append(args, "--remote-control", "--listen", "unix://"+auth.ControlSocket)
	raw := renderPlistWithWorkingDirectory(label, args, auth.Workspace)
	if len(raw) > 64<<10 {
		return nil, fmt.Errorf("app-server runtime policy too large")
	}
	return raw, nil
}

func renderPlistWithWorkingDirectory(label string, args []string, workingDirectory string) []byte {
	var out strings.Builder
	out.WriteString("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n")
	out.WriteString("<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n")
	out.WriteString("<plist version=\"1.0\">\n<dict>\n")
	writeKeyString(&out, "Label", label)
	out.WriteString("  <key>Disabled</key><false/>\n")
	out.WriteString("  <key>ProgramArguments</key>\n  <array>\n")
	for _, arg := range args {
		out.WriteString("    <string>")
		_ = xml.EscapeText(&out, []byte(arg))
		out.WriteString("</string>\n")
	}
	out.WriteString("  </array>\n")
	if workingDirectory != "" {
		writeKeyString(&out, "WorkingDirectory", workingDirectory)
	}
	out.WriteString("  <key>RunAtLoad</key><true/>\n")
	out.WriteString("  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>\n")
	out.WriteString("  <key>ThrottleInterval</key><integer>10</integer>\n")
	out.WriteString(fmt.Sprintf("  <key>ExitTimeOut</key><integer>%d</integer>\n", LaunchAgentExitTimeOutSeconds))
	writeKeyString(&out, "ProcessType", "Background")
	writeKeyString(&out, "StandardOutPath", "/dev/null")
	writeKeyString(&out, "StandardErrorPath", "/dev/null")
	out.WriteString("</dict>\n</plist>\n")
	return []byte(out.String())
}

func writeKeyString(out *strings.Builder, key, value string) {
	out.WriteString("  <key>")
	_ = xml.EscapeText(out, []byte(key))
	out.WriteString("</key><string>")
	_ = xml.EscapeText(out, []byte(value))
	out.WriteString("</string>\n")
}

func within(root, path string) bool {
	rel, err := filepath.Rel(root, path)
	return err == nil && rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator))
}
