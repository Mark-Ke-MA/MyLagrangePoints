package main

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/control"
	"codex-persona-router/internal/laptopdeploy"
	"codex-persona-router/internal/maincontrol"
	"codex-persona-router/internal/operatorauth"
	"codex-persona-router/internal/release"
	"codex-persona-router/internal/router"
	"codex-persona-router/internal/securefs"
	"codex-persona-router/internal/singleton"
	"codex-persona-router/internal/store"
)

type config struct {
	RuntimeLayout        string   `json:"runtime_layout,omitempty"`
	Persona              string   `json:"persona"`
	ProtectedMainTitle   string   `json:"protected_main_title"`
	StateDir             string   `json:"state_dir"`
	Database             string   `json:"database"`
	DigestKeyFile        string   `json:"digest_key_file"`
	CodexHome            string   `json:"codex_home"`
	Workspace            string   `json:"workspace"`
	PermissionProfile    string   `json:"permission_profile"`
	MainApproval         string   `json:"main_approval_policy"`
	PlatformApproval     string   `json:"platform_approval_policy"`
	RuntimeRoots         []string `json:"runtime_roots"`
	DefaultMainModel     string   `json:"default_main_model"`
	DefaultMainEffort    string   `json:"default_main_effort"`
	DefaultMainTier      string   `json:"default_main_service_tier"`
	HealthSocket         string   `json:"health_socket"`
	HistorySocket        string   `json:"main_history_socket"`
	MediaDir             string   `json:"media_dir"`
	PlatformMode         string   `json:"platform_mode,omitempty"`
	TelegramConfig       string   `json:"telegram_config_file,omitempty"`
	FeishuConfig         string   `json:"feishu_config_file,omitempty"`
	IngressDigestKeyFile string   `json:"ingress_digest_key_file,omitempty"`
}

type request struct {
	OperationID string `json:"operation_id"`
}

func strictDecode(raw []byte, target any) error {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		return err
	}
	var extra any
	if err := decoder.Decode(&extra); err != io.EOF {
		return fmt.Errorf("trailing data")
	}
	return nil
}

var rejectionStage = "arguments"

func reject(code int) {
	fmt.Fprintf(os.Stderr, "main control request rejected (stage: %s)\n", rejectionStage)
	os.Exit(code)
}

func controlMessage(result maincontrol.RotationResult, err error) (string, bool) {
	if result.RolledBack {
		if result.CleanupIncomplete {
			return "main control rollback applied; cleanup incomplete", true
		}
		return "main control rollback applied", true
	}
	if result.Committed {
		if result.CleanupIncomplete {
			return "main control rotation applied; cleanup incomplete", true
		}
		if err == nil {
			return "main control rotation applied", true
		}
	}
	// In particular, an aborted precommit rotation with incomplete cleanup must
	// never be described as committed.
	return "", false
}

func validOperationID(value string) bool {
	if len(value) < 1 || len(value) > 128 {
		return false
	}
	for _, r := range value {
		if (r < 'a' || r > 'z') && (r < 'A' || r > 'Z') &&
			(r < '0' || r > '9') && r != '-' && r != '_' {
			return false
		}
	}
	return true
}

func loadConfig(path string) (config, error) {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return config{}, fmt.Errorf("control config rejected")
	}
	defer securefs.Zero(raw)
	var cfg config
	if strictDecode(raw, &cfg) != nil || cfg.Persona == "" ||
		!maincontrol.ValidProtectedMainTitle(cfg.ProtectedMainTitle) ||
		!codexapp.ValidPermissionContract(cfg.PermissionProfile, cfg.MainApproval, cfg.PlatformApproval) ||
		!codexapp.ValidDeploymentRoots(cfg.RuntimeLayout, cfg.Workspace, cfg.RuntimeRoots) ||
		!codexapp.ValidMainExecutionDefaults(cfg.DefaultMainModel, cfg.DefaultMainEffort, cfg.DefaultMainTier) ||
		len(cfg.RuntimeRoots) == 0 || cfg.HealthSocket == "" || cfg.HistorySocket == "" || cfg.MediaDir == "" {
		return config{}, fmt.Errorf("control config rejected")
	}
	for _, path := range append([]string{cfg.StateDir, cfg.Database, cfg.DigestKeyFile, cfg.CodexHome, cfg.Workspace, cfg.HealthSocket, cfg.HistorySocket, cfg.MediaDir}, cfg.RuntimeRoots...) {
		if !filepath.IsAbs(path) || filepath.Clean(path) != path {
			return config{}, fmt.Errorf("control config rejected")
		}
	}
	for _, path := range []string{cfg.TelegramConfig, cfg.FeishuConfig, cfg.IngressDigestKeyFile} {
		if path != "" && (!filepath.IsAbs(path) || filepath.Clean(path) != path) {
			return config{}, fmt.Errorf("control config rejected")
		}
	}
	if !validControlPlatformMode(cfg.PlatformMode, cfg.TelegramConfig, cfg.FeishuConfig) {
		return config{}, fmt.Errorf("control config rejected")
	}
	if filepath.Dir(cfg.Database) != cfg.StateDir {
		return config{}, fmt.Errorf("control config rejected")
	}
	homeInfo, homeErr := os.Lstat(cfg.CodexHome)
	workspaceInfo, workspaceErr := os.Lstat(cfg.Workspace)
	if homeErr != nil || !homeInfo.IsDir() || homeInfo.Mode()&os.ModeSymlink != 0 || homeInfo.Mode().Perm() != 0700 ||
		workspaceErr != nil || !workspaceInfo.IsDir() || workspaceInfo.Mode()&os.ModeSymlink != 0 ||
		securefs.CheckPrivateFile(cfg.DigestKeyFile, false) != nil {
		return config{}, fmt.Errorf("control config rejected")
	}
	return cfg, nil
}

func validControlPlatformMode(mode, telegram, feishu string) bool {
	switch mode {
	case "":
		return true
	case "bridged":
		return telegram != "" || feishu != ""
	case "gui-only":
		return telegram == "" && feishu == ""
	default:
		return false
	}
}

func loadRequest(path string) (request, error) {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return request{}, fmt.Errorf("control request rejected")
	}
	defer securefs.Zero(raw)
	var req request
	if strictDecode(raw, &req) != nil || !validOperationID(req.OperationID) {
		return request{}, fmt.Errorf("control request rejected")
	}
	return req, nil
}

func authorize(candidateMarker string, testOnly bool, operatorApproval, explicitConfig string) (string, error) {
	candidate := candidateMarker != "" || testOnly
	production := operatorApproval != ""
	if candidate == production {
		return "", fmt.Errorf("exactly one control mode required")
	}
	if candidate {
		if explicitConfig == "" || release.AuthorizeCandidate(candidateMarker, testOnly) != nil {
			return "", fmt.Errorf("candidate control rejected")
		}
		return explicitConfig, nil
	}
	if explicitConfig != "" {
		return "", fmt.Errorf("production config injection rejected")
	}
	executable, err := os.Executable()
	if err != nil {
		return "", fmt.Errorf("operator executable rejected")
	}
	return operatorauth.AuthorizeProduction(operatorApproval, executable, operatorauth.CurrentEUID())
}

func acquireOperatorLock(stateDir string, initialize bool) (*singleton.Lock, error) {
	if initialize {
		return singleton.Acquire(stateDir)
	}
	return singleton.AcquireExisting(stateDir)
}

func main() {
	action := flag.String("action", "", "check, initialize, rotate, rollback, or abort-created")
	requestFile := flag.String("request-file", "", "protected idempotent operator request")
	bindingsFile := flag.String("bindings-file", "", "protected initial owner/endpoint bindings")
	configPath := flag.String("config", "", "candidate-only router config")
	candidateMarker := flag.String("candidate-marker", "", "candidate marker")
	testOnly := flag.Bool("test-only-gate", false, "enter offline candidate mode")
	operatorApproval := flag.String("operator-approval", "", "manual-owner production approval")
	deployment := flag.String("laptop-deployment", "", "owner-controlled Laptop deployment manifest")
	flag.Parse()
	if (*action != "check" && *action != "initialize" && *action != "rotate" && *action != "rollback" && *action != "abort-created") ||
		(*action != "check" && *requestFile == "") || (*action == "initialize") != (*bindingsFile != "") ||
		flag.NArg() != 0 {
		reject(2)
	}
	var path string
	var err error
	rejectionStage = "authorization"
	if *deployment != "" {
		path = *configPath
		if *candidateMarker != "" || *testOnly || *operatorApproval != "" {
			reject(2)
		}
		err = laptopdeploy.Authorize(*deployment, path)
	} else {
		path, err = authorize(*candidateMarker, *testOnly, *operatorApproval, *configPath)
	}
	if err != nil {
		reject(2)
	}
	rejectionStage = "configuration"
	cfg, err := loadConfig(path)
	if err != nil {
		reject(1)
	}
	if *action == "check" {
		fmt.Println("main control configuration accepted")
		return
	}
	rejectionStage = "request"
	req, err := loadRequest(*requestFile)
	if err != nil {
		reject(1)
	}
	rejectionStage = "operator_lock"
	instance, err := acquireOperatorLock(cfg.StateDir, *action == "initialize")
	if err != nil {
		// The expected production meaning is that Router is still running.
		reject(1)
	}
	defer instance.Close()
	rejectionStage = "digest_key"
	key, err := securefs.LoadPrivate(cfg.DigestKeyFile)
	if err != nil || len(key) < 32 {
		securefs.Zero(key)
		reject(1)
	}
	rejectionStage = "store"
	st, err := store.Open(cfg.Database, cfg.Persona, key)
	securefs.Zero(key)
	if err != nil {
		reject(1)
	}
	defer st.Close()
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	externalObserver := router.ExternalObserver{Store: st, TTL: 10 * time.Minute}
	rejectionStage = "backend_client"
	client, err := codexapp.New(ctx, codexapp.Config{
		CodexHome: cfg.CodexHome, Workspace: cfg.Workspace,
		PermissionProfile: cfg.PermissionProfile, MainApprovalPolicy: cfg.MainApproval,
		PlatformApprovalPolicy: cfg.PlatformApproval,
		RuntimeWorkspaceRoots:  append([]string(nil), cfg.RuntimeRoots...),
		DefaultMainModel:       cfg.DefaultMainModel, DefaultMainEffort: cfg.DefaultMainEffort,
		DefaultMainServiceTier: cfg.DefaultMainTier,
		ServiceName:            "codex_main_control", External: externalObserver,
	})
	if err != nil {
		reject(1)
	}
	defer client.Close()
	operator := &maincontrol.Operator{
		Store: st, Threads: client, Workspace: cfg.Workspace,
		ProtectedMainTitle: cfg.ProtectedMainTitle,
	}
	var result maincontrol.RotationResult
	rejectionStage = "control_operation"
	if *action == "abort-created" {
		if err := operator.AbortCreated(ctx, req.OperationID); err != nil {
			reject(1)
		}
		fmt.Println("main control uncommitted candidate aborted")
		return
	}
	if *action == "initialize" {
		bindings, loadErr := control.LoadBindingsFromProtectedFile(*bindingsFile)
		if loadErr != nil {
			reject(1)
		}
		result, err = operator.Initialize(ctx, req.OperationID, bindings.Owners, bindings.Endpoints)
	} else if *action == "rotate" {
		result, err = operator.Rotate(ctx, req.OperationID)
	} else {
		result, err = operator.Rollback(ctx, req.OperationID)
	}
	statusText, accepted := controlMessage(result, err)
	if !accepted {
		reject(1)
	}
	if *action == "initialize" {
		if result.CleanupIncomplete {
			statusText = "main control initialization applied; cleanup incomplete"
		} else {
			statusText = "main control initialization applied"
		}
	}
	fmt.Println(statusText)
}
