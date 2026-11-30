package main

import (
	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/control"
	"codex-persona-router/internal/laptopdeploy"
	"codex-persona-router/internal/maincontrol"
	"codex-persona-router/internal/release"
	"codex-persona-router/internal/securefs"
	"codex-persona-router/internal/singleton"
	"codex-persona-router/internal/store"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
)

type config struct {
	RuntimeLayout        string   `json:"runtime_layout,omitempty"`
	Persona              string   `json:"persona"`
	ProtectedMainTitle   string   `json:"protected_main_title"`
	StateDir             string   `json:"state_dir"`
	Database             string   `json:"database"`
	IngressDigestKeyFile string   `json:"ingress_digest_key_file,omitempty"`
	DigestKeyFile        string   `json:"digest_key_file"`
	CodexHome            string   `json:"codex_home"`
	Workspace            string   `json:"workspace"`
	PermissionProfile    string   `json:"permission_profile"`
	MainApprovalPolicy   string   `json:"main_approval_policy"`
	PlatformApproval     string   `json:"platform_approval_policy"`
	RuntimeRoots         []string `json:"runtime_roots"`
	DefaultMainModel     string   `json:"default_main_model"`
	DefaultMainEffort    string   `json:"default_main_effort"`
	DefaultMainTier      string   `json:"default_main_service_tier"`
	HealthSocket         string   `json:"health_socket"`
	HistorySocket        string   `json:"main_history_socket"`
	MediaDir             string   `json:"media_dir"`
	PlatformMode         string   `json:"platform_mode,omitempty"`
	TelegramConfigFile   string   `json:"telegram_config_file,omitempty"`
	FeishuConfigFile     string   `json:"feishu_config_file,omitempty"`
}
type reconcileRequest struct {
	JobID         string `json:"job_id"`
	EvidenceToken string `json:"evidence_token"`
	Disposition   string `json:"disposition"`
}

func main() {
	validatePath := flag.String("validate-config", "", "validate a candidate config")
	action := flag.String("action", "", "bootstrap, reconcile, or serve")
	configPath := flag.String("config", "", "protected candidate config")
	threadFile := flag.String("thread-file", "", "protected existing main thread file")
	bindingsFile := flag.String("bindings-file", "", "protected owner/endpoint bindings")
	reconcileFile := flag.String("reconcile-file", "", "protected reconciliation request")
	testOnly := flag.Bool("test-only-gate", false, "explicitly enter locked candidate test mode")
	marker := flag.String("candidate-marker", "", "absolute CANDIDATE_NOT_DEPLOYABLE marker")
	releaseApproval := flag.String("release-approval", "", "protected release activation approval")
	deployment := flag.String("laptop-deployment", "", "owner-controlled Laptop deployment manifest")
	flag.Parse()
	if *validatePath != "" {
		if *action != "" || *configPath != "" {
			reject(2)
		}
		if err := validate(*validatePath); err != nil {
			reject(1)
		}
		fmt.Println("configuration valid")
		return
	}
	if *action == "" || *configPath == "" {
		reject(2)
	}
	if err := validateActionInputs(*action, *threadFile, *bindingsFile, *reconcileFile); err != nil {
		reject(2)
	}
	if *deployment != "" {
		if *marker != "" || *testOnly || *releaseApproval != "" || laptopdeploy.Authorize(*deployment, *configPath) != nil {
			reject(2)
		}
	} else {
		if err := authorizeMode(*marker, *testOnly, *releaseApproval, *action, *configPath); err != nil {
			reject(2)
		}
	}
	cfg, err := loadConfig(*configPath)
	if err != nil {
		reject(1)
	}
	instance, err := singleton.Acquire(cfg.StateDir)
	if err != nil {
		reject(1)
	}
	defer instance.Close()
	st, err := openConfiguredStore(cfg)
	if err != nil {
		reject(1)
	}
	defer st.Close()
	switch *action {
	case "bootstrap":
		if err := control.BootstrapFromProtectedFiles(st, *threadFile, *bindingsFile); err != nil {
			reject(1)
		}
		fmt.Println("bootstrap applied")
	case "reconcile":
		raw, err := securefs.LoadPrivate(*reconcileFile)
		if err != nil {
			reject(1)
		}
		defer securefs.Zero(raw)
		var request reconcileRequest
		if json.Unmarshal(raw, &request) != nil || control.Reconcile(st, request.JobID, request.EvidenceToken, request.Disposition) != nil {
			reject(1)
		}
		fmt.Println("reconciliation applied")
	case "serve":
		ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
		defer stop()
		if err := serveCandidate(ctx, cfg, st); err != nil {
			reject(1)
		}
	default:
		reject(2)
	}
}
func reject(code int) { fmt.Fprintln(os.Stderr, "candidate request rejected"); os.Exit(code) }
func validateActionInputs(action, threadFile, bindingsFile, reconcileFile string) error {
	switch action {
	case "bootstrap":
		if threadFile == "" || bindingsFile == "" || reconcileFile != "" {
			return fmt.Errorf("bootstrap inputs rejected")
		}
	case "reconcile":
		if reconcileFile == "" || threadFile != "" || bindingsFile != "" {
			return fmt.Errorf("reconcile inputs rejected")
		}
	case "serve":
		if threadFile != "" || bindingsFile != "" || reconcileFile != "" {
			return fmt.Errorf("serve inputs rejected")
		}
	default:
		return fmt.Errorf("action rejected")
	}
	return nil
}
func authorizeMode(marker string, testOnly bool, authorization, action, configPath string) error {
	candidateRequested := marker != "" || testOnly
	releaseRequested := authorization != ""
	if candidateRequested == releaseRequested {
		return fmt.Errorf("exactly one execution mode required")
	}
	if candidateRequested {
		return requireCandidateGate(marker, testOnly)
	}
	executable, err := os.Executable()
	if err != nil {
		return fmt.Errorf("release executable rejected")
	}
	return release.AuthorizeInvocation(authorization, executable, configPath, action)
}
func requireCandidateGate(path string, explicit bool) error {
	return release.AuthorizeCandidate(path, explicit)
}
func loadConfig(path string) (config, error) {
	if err := validate(path); err != nil {
		return config{}, err
	}
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return config{}, err
	}
	defer securefs.Zero(raw)
	var cfg config
	if json.Unmarshal(raw, &cfg) != nil {
		return config{}, fmt.Errorf("invalid config")
	}
	return cfg, nil
}
func openConfiguredStore(cfg config) (*store.Store, error) {
	key, err := securefs.LoadPrivate(cfg.DigestKeyFile)
	if err != nil || len(key) < 32 {
		return nil, fmt.Errorf("digest key rejected")
	}
	defer securefs.Zero(key)
	ingress := key
	if cfg.IngressDigestKeyFile != "" {
		ingress, err = securefs.LoadPrivate(cfg.IngressDigestKeyFile)
		if err != nil || len(ingress) < 32 {
			return nil, fmt.Errorf("ingress key rejected")
		}
		defer securefs.Zero(ingress)
	}
	st, err := store.Open(cfg.Database, cfg.Persona, key)
	if err != nil {
		return nil, err
	}
	if err := st.ConfigureIngressKey(ingress); err != nil {
		st.Close()
		return nil, err
	}
	return st, nil
}
func validate(path string) error {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return err
	}
	defer securefs.Zero(raw)
	var c config
	if json.Unmarshal(raw, &c) != nil {
		return fmt.Errorf("invalid config")
	}
	if c.Persona == "" || !maincontrol.ValidProtectedMainTitle(c.ProtectedMainTitle) || c.StateDir == "" || c.Database == "" || c.DigestKeyFile == "" || c.CodexHome == "" || c.Workspace == "" || c.HealthSocket == "" || c.HistorySocket == "" || c.MediaDir == "" {
		return fmt.Errorf("incomplete config")
	}
	if !codexapp.ValidPermissionContract(c.PermissionProfile, c.MainApprovalPolicy, c.PlatformApproval) {
		return fmt.Errorf("permission contract rejected")
	}
	if !codexapp.ValidMainExecutionDefaults(c.DefaultMainModel, c.DefaultMainEffort, c.DefaultMainTier) {
		return fmt.Errorf("main execution defaults rejected")
	}
	if len(c.RuntimeRoots) == 0 {
		return fmt.Errorf("runtime roots required")
	}
	for _, p := range []string{c.StateDir, c.Database, c.DigestKeyFile, c.CodexHome, c.Workspace, c.HealthSocket, c.HistorySocket, c.MediaDir} {
		if !filepath.IsAbs(p) {
			return fmt.Errorf("non-absolute path")
		}
	}
	for _, p := range []string{c.TelegramConfigFile, c.FeishuConfigFile} {
		if p != "" {
			if !filepath.IsAbs(p) {
				return fmt.Errorf("non-absolute adapter config")
			}
			if err := securefs.CheckPrivateFile(p, false); err != nil {
				return err
			}
		}
	}
	if !validPlatformMode(c.PlatformMode, c.TelegramConfigFile, c.FeishuConfigFile) {
		return fmt.Errorf("platform mode rejected")
	}
	if filepath.Dir(c.Database) != c.StateDir || (c.RuntimeLayout != "laptop-v1" && filepath.Dir(c.HealthSocket) != c.StateDir) {
		return fmt.Errorf("state paths escape state directory")
	}
	historyPersonaDir := filepath.Dir(c.HistorySocket)
	if c.RuntimeLayout != "laptop-v1" && (filepath.Base(c.HistorySocket) != "history.sock" || filepath.Base(historyPersonaDir) != c.Persona ||
		filepath.Base(filepath.Dir(historyPersonaDir)) != "main-history") {
		return fmt.Errorf("main history path rejected")
	}
	if err := securefs.EnsurePrivateDir(filepath.Dir(c.HistorySocket)); err != nil {
		return err
	}
	if !within(c.StateDir, c.MediaDir) {
		return fmt.Errorf("media directory escapes state directory")
	}
	if err := securefs.EnsurePrivateDir(c.StateDir); err != nil {
		return err
	}
	if err := securefs.EnsurePrivateDir(c.MediaDir); err != nil {
		return err
	}
	if err := securefs.CheckPrivateFile(c.DigestKeyFile, false); err != nil {
		return err
	}
	if info, err := os.Lstat(c.CodexHome); err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 ||
		info.Mode().Perm() != 0700 {
		return fmt.Errorf("unsafe Codex home")
	}
	if err := securefs.CheckNoSymlinkAncestors(filepath.Dir(c.CodexHome)); err != nil {
		return fmt.Errorf("unsafe Codex home ancestor")
	}
	if info, err := os.Lstat(c.Workspace); err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
		return fmt.Errorf("unsafe workspace")
	}
	if c.RuntimeLayout == "laptop-v1" {
		if !codexapp.ValidDeploymentRoots(c.RuntimeLayout, c.Workspace, c.RuntimeRoots) {
			return fmt.Errorf("Laptop roots rejected")
		}
	} else {
		if c.RuntimeLayout != "" {
			return fmt.Errorf("unknown layout")
		}
		if err := validateRuntimeRoots(c.Workspace, c.RuntimeRoots); err != nil {
			return err
		}
	}
	return nil
}

func validPlatformMode(mode, telegram, feishu string) bool {
	switch mode {
	case "":
		// Legacy reviewed releases predate this field.
		return true
	case "bridged":
		return telegram != "" || feishu != ""
	case "gui-only":
		return telegram == "" && feishu == ""
	default:
		return false
	}
}

func validateRuntimeRoots(workspace string, roots []string) error {
	if !codexapp.ValidStandardRuntimeRoots(workspace, roots) {
		return fmt.Errorf("standard runtime roots rejected")
	}
	home, _ := os.UserHomeDir()
	privateBoundary := ""
	for current := workspace; current != string(filepath.Separator); current = filepath.Dir(current) {
		if strings.HasPrefix(filepath.Base(current), "Private_") && filepath.Base(filepath.Dir(current)) == "CodexSpace" {
			privateBoundary = current
			break
		}
	}
	if privateBoundary == "" || !within(privateBoundary, workspace) {
		return fmt.Errorf("workspace outside persona private boundary")
	}
	codexSpace := filepath.Dir(privateBoundary)
	publicInbox := filepath.Join(codexSpace, "Public_Inbox")
	publicTools := filepath.Join(codexSpace, "Public_Tools")
	expected := map[string]bool{
		privateBoundary: true,
		publicInbox:     true,
		publicTools:     true,
	}
	if len(roots) != len(expected) {
		return fmt.Errorf("incomplete standard runtime roots")
	}
	for _, root := range roots {
		if !filepath.IsAbs(root) || filepath.Clean(root) != root || root == string(filepath.Separator) || root == home ||
			filepath.Base(root) == "CodexSpace" {
			return fmt.Errorf("unsafe runtime root")
		}
		info, err := os.Lstat(root)
		if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
			return fmt.Errorf("unsafe runtime root")
		}
		evaluated, err := filepath.EvalSymlinks(root)
		if err != nil || !canonicalRuntimePath(root, evaluated) {
			return fmt.Errorf("non-canonical runtime root")
		}
		if !expected[root] {
			return fmt.Errorf("runtime root outside standard persona boundary")
		}
		delete(expected, root)
	}
	if len(expected) != 0 {
		return fmt.Errorf("incomplete standard runtime roots")
	}
	return nil
}

func canonicalRuntimePath(configured, evaluated string) bool {
	if configured == evaluated {
		return true
	}
	for _, prefix := range []string{"/var", "/tmp", "/etc"} {
		if configured == prefix || strings.HasPrefix(configured, prefix+string(filepath.Separator)) {
			return evaluated == "/private"+configured
		}
	}
	return false
}
