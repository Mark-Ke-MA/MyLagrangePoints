package launcher

import (
	"bytes"
	"codex-persona-router/internal/ownerpolicy"
	"codex-persona-router/internal/securefs"
	"codex-persona-router/internal/toolchain"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"syscall"
)

type Config struct {
	CodexBinary    string `json:"codex_binary"`
	UnixHome       string `json:"unix_home"`
	CodexHome      string `json:"codex_home"`
	Workspace      string `json:"workspace"`
	ControlSocket  string `json:"control_socket"`
	UserConfigSeed string `json:"codex_user_config_seed_source"`
	RuntimePolicy  string `json:"codex_runtime_policy_source"`
	OwnerPolicy    string `json:"owner_policy_source,omitempty"`
}

type Plan struct {
	Binary, Workspace                                 string
	UserConfigSeedSource, UserConfigTarget            string
	UserConfigBackupTarget                            string
	RuntimePolicySource                               string
	OwnerPolicy, ReadablePolicy, UnixHome, PolicyRoot string
	Args, Env                                         []string
}

func Load(path string) (Plan, error) {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return Plan{}, err
	}
	defer securefs.Zero(raw)
	var cfg Config
	if json.Unmarshal(raw, &cfg) != nil {
		return Plan{}, fmt.Errorf("launcher config rejected")
	}
	return Validate(cfg)
}

func Validate(cfg Config) (Plan, error) {
	for _, path := range []string{
		cfg.CodexBinary, cfg.UnixHome, cfg.CodexHome, cfg.Workspace,
		cfg.ControlSocket, cfg.UserConfigSeed, cfg.RuntimePolicy,
	} {
		if !filepath.IsAbs(path) || filepath.Clean(path) != path {
			return Plan{}, fmt.Errorf("launcher path rejected")
		}
	}
	userHome, err := os.UserHomeDir()
	if err != nil {
		return Plan{}, fmt.Errorf("Unix home rejected")
	}
	canonicalUserHome, err := filepath.EvalSymlinks(userHome)
	if err != nil || cfg.UnixHome != canonicalUserHome {
		return Plan{}, fmt.Errorf("Unix home rejected")
	}
	canonicalConfiguredHome, err := filepath.EvalSymlinks(cfg.UnixHome)
	if err != nil || canonicalConfiguredHome != canonicalUserHome {
		return Plan{}, fmt.Errorf("Unix home rejected")
	}
	binary, err := os.Lstat(cfg.CodexBinary)
	if err != nil || !binary.Mode().IsRegular() || binary.Mode()&os.ModeSymlink != 0 ||
		binary.Mode().Perm()&0022 != 0 || binary.Mode().Perm()&0111 == 0 {
		return Plan{}, fmt.Errorf("Codex binary rejected")
	}
	if err := securefs.CheckNoSymlinkAncestors(filepath.Dir(cfg.CodexBinary)); err != nil {
		return Plan{}, fmt.Errorf("Codex binary ancestor rejected")
	}
	for _, dir := range []string{cfg.CodexHome, cfg.Workspace, filepath.Dir(cfg.ControlSocket)} {
		info, err := os.Lstat(dir)
		if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 || info.Mode().Perm()&0022 != 0 ||
			securefs.CheckNoSymlinkAncestors(filepath.Dir(dir)) != nil {
			return Plan{}, fmt.Errorf("launcher directory rejected")
		}
	}
	for _, privateDir := range []string{cfg.CodexHome, filepath.Dir(cfg.ControlSocket)} {
		info, err := os.Lstat(privateDir)
		if err != nil || info.Mode().Perm() != 0700 {
			return Plan{}, fmt.Errorf("launcher private directory rejected")
		}
	}
	expected := filepath.Join(cfg.CodexHome, "app-server-control", "app-server-control.sock")
	if cfg.ControlSocket != expected {
		return Plan{}, fmt.Errorf("control socket escaped persona home")
	}
	for _, source := range []string{cfg.UserConfigSeed, cfg.RuntimePolicy} {
		if err := securefs.CheckPrivateFile(source, false); err != nil {
			return Plan{}, fmt.Errorf("Codex config source rejected")
		}
	}
	policyRoot := ""
	readablePolicy := ""
	if cfg.OwnerPolicy != "" {
		persona := filepath.Base(cfg.CodexHome)
		policyRoot = filepath.Join(cfg.UnixHome, ".codex-owner-policy", persona)
		if cfg.OwnerPolicy != filepath.Join(policyRoot, "applied-roots.txt") ||
			securefs.CheckPrivateFile(cfg.OwnerPolicy, false) != nil {
			return Plan{}, fmt.Errorf("owner policy source rejected")
		}
		readablePolicy = filepath.Join(policyRoot, "applied-readable-roots.txt")
		if securefs.CheckPrivateFile(readablePolicy, false) != nil {
			return Plan{}, fmt.Errorf("owner readable policy source rejected")
		}
	}
	plan := Plan{
		Binary: cfg.CodexBinary, Workspace: cfg.Workspace,
		UserConfigSeedSource: cfg.UserConfigSeed,
		UserConfigTarget:     filepath.Join(cfg.CodexHome, "config.toml"),
		RuntimePolicySource:  cfg.RuntimePolicy,
		OwnerPolicy:          cfg.OwnerPolicy,
		ReadablePolicy:       readablePolicy,
		UnixHome:             cfg.UnixHome,
		PolicyRoot:           policyRoot,
		Env:                  toolchain.Environment(cfg.UnixHome, cfg.CodexHome),
	}
	overrides, err := RuntimeOverrides(plan)
	if err != nil {
		return Plan{}, err
	}
	plan.Args = []string{cfg.CodexBinary, "app-server"}
	for _, override := range overrides {
		plan.Args = append(plan.Args, "-c", override)
	}
	plan.Args = append(plan.Args, "--remote-control", "--listen", "unix://"+cfg.ControlSocket)
	return plan, nil
}

// InstallCodexConfig seeds config.toml once, then only removes keys owned by
// Router. All other Codex and GUI settings are preserved byte-for-byte.
func InstallCodexConfig(plan Plan) error {
	seed, err := securefs.LoadPrivate(plan.UserConfigSeedSource)
	if err != nil {
		return fmt.Errorf("Codex user config seed rejected")
	}
	defer securefs.Zero(seed)
	if len(seed) == 0 {
		return fmt.Errorf("Codex config source rejected")
	}
	existing, exists, err := securefs.LoadPrivateMaybe(plan.UserConfigTarget, securefs.DefaultMaxPrivateBytes)
	if err != nil {
		return fmt.Errorf("active Codex user config rejected")
	}
	if exists {
		defer securefs.Zero(existing)
		cleaned, changed, err := StripManagedConfig(existing)
		if err != nil {
			return fmt.Errorf("active Codex user config rejected")
		}
		defer securefs.Zero(cleaned)
		if changed {
			if plan.UserConfigBackupTarget != "" {
				if err := createPrivateBackup(plan.UserConfigBackupTarget, existing); err != nil {
					return fmt.Errorf("active Codex user config backup failed")
				}
			}
			if err := atomicInstall(plan.UserConfigTarget, cleaned); err != nil {
				return fmt.Errorf("active Codex user config install failed")
			}
		}
	} else if err := atomicInstall(plan.UserConfigTarget, seed); err != nil {
		return fmt.Errorf("active Codex user config install failed")
	}
	return nil
}

func createPrivateBackup(target string, raw []byte) error {
	if !filepath.IsAbs(target) || filepath.Clean(target) != target || len(raw) == 0 {
		return fmt.Errorf("Codex user config backup rejected")
	}
	if err := securefs.EnsurePrivateDir(filepath.Dir(target)); err != nil {
		return err
	}
	file, err := os.OpenFile(target, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	if _, err := file.Write(raw); err != nil {
		file.Close()
		return err
	}
	if err := file.Sync(); err != nil {
		file.Close()
		return err
	}
	return file.Close()
}

// RuntimeOverrides converts the deliberately small, release-validated policy
// TOML into app-server -c overrides. The base config is sanitized separately,
// so map-valued settings cannot retain stale roots from an older release.
func RuntimeOverrides(plan Plan) ([]string, error) {
	if plan.OwnerPolicy == "" {
		raw, err := securefs.LoadPrivate(plan.RuntimePolicySource)
		if err != nil {
			return nil, fmt.Errorf("Codex runtime policy rejected")
		}
		defer securefs.Zero(raw)
		return ParseRuntimeOverrides(raw)
	}
	if plan.ReadablePolicy == "" && plan.PolicyRoot != "" {
		plan.ReadablePolicy = filepath.Join(plan.PolicyRoot, "applied-readable-roots.txt")
	}
	raw, err := ownerpolicy.RenderFiles(
		plan.RuntimePolicySource, plan.OwnerPolicy, plan.ReadablePolicy, plan.UnixHome, plan.PolicyRoot,
	)
	if err != nil {
		return nil, fmt.Errorf("Codex runtime policy rejected")
	}
	defer securefs.Zero(raw)
	return ParseRuntimeOverrides(raw)
}

func ParseRuntimeOverrides(raw []byte) ([]string, error) {
	section := ""
	sections := map[string][]string{}
	for _, rawLine := range strings.Split(string(raw), "\n") {
		line := strings.TrimSpace(rawLine)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		if strings.HasPrefix(line, "[") && strings.HasSuffix(line, "]") {
			section = strings.TrimSpace(strings.TrimSuffix(strings.TrimPrefix(line, "["), "]"))
			if section == "" || strings.HasPrefix(section, "[") || strings.HasSuffix(section, "]") {
				return nil, fmt.Errorf("Codex runtime policy rejected")
			}
			continue
		}
		separator := strings.IndexByte(line, '=')
		if separator < 1 {
			return nil, fmt.Errorf("Codex runtime policy rejected")
		}
		key := strings.TrimSpace(line[:separator])
		value := strings.TrimSpace(line[separator+1:])
		if key == "" || value == "" {
			return nil, fmt.Errorf("Codex runtime policy rejected")
		}
		sections[section] = append(sections[section], key+"="+value)
	}
	root := sections[""]
	if len(root) != 1 || !strings.HasPrefix(root[0], "default_permissions=") {
		return nil, fmt.Errorf("Codex runtime policy rejected")
	}
	overrides := []string{root[0]}
	if proxy := sections["features.network_proxy"]; len(proxy) > 0 {
		overrides = append(overrides, "features.network_proxy={"+strings.Join(proxy, ",")+"}")
	}
	standard := append([]string(nil), sections["permissions.persona-standard"]...)
	standard = appendInlineTable(standard, "workspace_roots", sections["permissions.persona-standard.workspace_roots"])
	standard = appendInlineTable(standard, "filesystem", sections["permissions.persona-standard.filesystem"])
	standardNetwork := append([]string(nil), sections["permissions.persona-standard.network"]...)
	standardNetwork = appendInlineTable(standardNetwork, "domains", sections["permissions.persona-standard.network.domains"])
	standard = appendInlineTable(standard, "network", standardNetwork)
	if len(standard) > 0 {
		overrides = append(overrides, "permissions.persona-standard={"+strings.Join(standard, ",")+"}")
	}
	networked := append([]string(nil), sections["permissions.persona-networked"]...)
	networkedNetwork := append([]string(nil), sections["permissions.persona-networked.network"]...)
	networkedNetwork = appendInlineTable(networkedNetwork, "domains", sections["permissions.persona-networked.network.domains"])
	networked = appendInlineTable(networked, "network", networkedNetwork)
	if len(networked) > 0 {
		overrides = append(overrides, "permissions.persona-networked={"+strings.Join(networked, ",")+"}")
	}
	projectCount := 0
	for name, values := range sections {
		if strings.HasPrefix(name, "projects.") {
			projectCount++
			overrides = append(overrides, name+"={"+strings.Join(values, ",")+"}")
			continue
		}
		if name == "" || name == "features.network_proxy" || strings.HasPrefix(name, "permissions.persona-standard") ||
			strings.HasPrefix(name, "permissions.persona-networked") {
			continue
		}
		return nil, fmt.Errorf("Codex runtime policy rejected")
	}
	if len(overrides) != 5 || projectCount != 1 {
		return nil, fmt.Errorf("Codex runtime policy rejected")
	}
	return overrides, nil
}

func appendInlineTable(target []string, key string, values []string) []string {
	if len(values) == 0 {
		return target
	}
	return append(target, key+"={"+strings.Join(values, ",")+"}")
}

func StripManagedConfig(raw []byte) ([]byte, bool, error) {
	if len(raw) == 0 {
		return nil, false, fmt.Errorf("active Codex user config rejected")
	}
	lines := strings.SplitAfter(string(raw), "\n")
	section := ""
	managedSection := false
	multiline := ""
	changed := false
	var out strings.Builder
	for _, withEnding := range lines {
		line := strings.TrimSuffix(withEnding, "\n")
		if multiline != "" {
			out.WriteString(withEnding)
			if multilineClosed(line, multiline) {
				multiline = ""
			}
			continue
		}
		trimmed := strings.TrimSpace(line)
		startsMultiline := multilineStart(line)
		if strings.HasPrefix(trimmed, "[") && strings.HasSuffix(trimmed, "]") {
			section = strings.TrimSpace(strings.TrimSuffix(strings.TrimPrefix(trimmed, "["), "]"))
			managedSection = section == "permissions" || strings.HasPrefix(section, "permissions.") ||
				section == "features.network_proxy" || strings.HasPrefix(section, "features.network_proxy.")
			if managedSection {
				changed = true
				continue
			}
		}
		if managedSection {
			if startsMultiline != "" {
				return nil, false, fmt.Errorf("active Codex user config rejected")
			}
			changed = true
			continue
		}
		if trimmed != "" && !strings.HasPrefix(trimmed, "#") {
			separator := strings.IndexByte(trimmed, '=')
			if separator > 0 {
				key := strings.TrimSpace(trimmed[:separator])
				managedKey := section == "" && (key == "default_permissions" || key == "permissions" ||
					strings.HasPrefix(key, "permissions.") || key == "features.network_proxy" ||
					strings.HasPrefix(key, "features.network_proxy."))
				if section == "features" && (key == "network_proxy" || strings.HasPrefix(key, "network_proxy.")) {
					managedKey = true
				}
				if managedKey {
					if startsMultiline != "" {
						return nil, false, fmt.Errorf("active Codex user config rejected")
					}
					changed = true
					continue
				}
			}
		}
		out.WriteString(withEnding)
		if startsMultiline != "" {
			multiline = startsMultiline
		}
	}
	cleaned := []byte(out.String())
	if len(bytes.TrimSpace(cleaned)) == 0 {
		return nil, false, fmt.Errorf("active Codex user config rejected")
	}
	return cleaned, changed, nil
}

func multilineStart(line string) string {
	for i := 0; i+2 < len(line); i++ {
		if line[i] == '#' {
			return ""
		}
		if line[i:i+3] != `"""` && line[i:i+3] != `'''` {
			continue
		}
		delimiter := line[i : i+3]
		if delimiter == `"""` && i > 0 && line[i-1] == '\\' {
			continue
		}
		if multilineClosed(line[i+3:], delimiter) {
			return ""
		}
		return delimiter
	}
	return ""
}

func multilineClosed(line, delimiter string) bool {
	for offset := 0; ; {
		at := strings.Index(line[offset:], delimiter)
		if at < 0 {
			return false
		}
		at += offset
		if delimiter == `'''` || at == 0 || line[at-1] != '\\' {
			return true
		}
		offset = at + len(delimiter)
	}
}

func atomicInstall(target string, source []byte) error {
	if filepath.Dir(target) == "" ||
		filepath.Dir(target) != filepath.Clean(filepath.Dir(target)) {
		return fmt.Errorf("active Codex config rejected")
	}
	temp, err := os.CreateTemp(filepath.Dir(target), ".config-install-*")
	if err != nil {
		return fmt.Errorf("active Codex config install failed")
	}
	tempPath := temp.Name()
	defer os.Remove(tempPath)
	if err := temp.Chmod(0600); err != nil {
		temp.Close()
		return fmt.Errorf("active Codex config install failed")
	}
	if _, err := temp.Write(source); err != nil {
		temp.Close()
		return fmt.Errorf("active Codex config install failed")
	}
	if err := temp.Sync(); err != nil {
		temp.Close()
		return fmt.Errorf("active Codex config install failed")
	}
	if err := temp.Close(); err != nil {
		return fmt.Errorf("active Codex config install failed")
	}
	if err := os.Rename(tempPath, target); err != nil {
		return fmt.Errorf("active Codex config install failed")
	}
	installed, err := securefs.LoadPrivate(target)
	if err != nil {
		return fmt.Errorf("active Codex config install failed")
	}
	matches := bytes.Equal(source, installed)
	securefs.Zero(installed)
	if !matches {
		return fmt.Errorf("active Codex config install failed")
	}
	parent, err := os.Open(filepath.Dir(target))
	if err != nil {
		return fmt.Errorf("active Codex config install failed")
	}
	defer parent.Close()
	if err := parent.Sync(); err != nil {
		return fmt.Errorf("active Codex config install failed")
	}
	return nil
}

func RedirectOutputToNull() error {
	file, err := os.OpenFile("/dev/null", os.O_WRONLY, 0)
	if err != nil {
		return err
	}
	defer file.Close()
	if err := syscall.Dup2(int(file.Fd()), int(os.Stdout.Fd())); err != nil {
		return err
	}
	return syscall.Dup2(int(file.Fd()), int(os.Stderr.Fd()))
}
