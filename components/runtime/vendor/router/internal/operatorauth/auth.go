package operatorauth

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"syscall"

	"codex-persona-router/internal/release"
	"codex-persona-router/internal/securefs"
)

const (
	SchemaVersion              = 2
	BoundarySameUIDManualOwner = "same_uid_manual_operator"
)

// Approval is intentionally separate from the router activation approval.
// The manual-owner boundary deliberately shares the runtime login UID. It
// isolates the network/message control path, not a malicious same-login
// process; same-login compromise is a whole-host incident in this design.
type Approval struct {
	SchemaVersion            int    `json:"schema_version"`
	BoundaryMode             string `json:"boundary_mode"`
	OperatorUID              int    `json:"operator_uid"`
	RuntimeUID               int    `json:"runtime_uid"`
	OperatorBinary           string `json:"operator_binary"`
	OperatorBinarySHA256     string `json:"operator_binary_sha256"`
	RouterActivationApproval string `json:"router_activation_approval"`
}

func strictJSON(raw []byte, target any) error {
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

func validatePrincipal(boundary string, operatorUID, runtimeUID, effectiveUID int) error {
	if boundary != BoundarySameUIDManualOwner ||
		operatorUID < 0 || runtimeUID < 0 ||
		operatorUID != runtimeUID || effectiveUID != operatorUID {
		return fmt.Errorf("operator principal rejected")
	}
	return nil
}

func hashExecutable(path string) (string, error) {
	if !filepath.IsAbs(path) {
		return "", fmt.Errorf("operator executable rejected")
	}
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Mode()&os.ModeSymlink != 0 || info.Mode().Perm()&0111 == 0 ||
		info.Mode().Perm()&0022 != 0 || info.Size() > 128<<20 {
		return "", fmt.Errorf("operator executable rejected")
	}
	f, err := os.Open(path)
	if err != nil {
		return "", fmt.Errorf("operator executable rejected")
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", fmt.Errorf("operator executable rejected")
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

// AuthorizeProduction returns the already reviewed router config path. It does
// not create an operator approval or widen the normal Router action surface;
// materializing that approval is a separate live promotion gate.
func AuthorizeProduction(approvalPath, executable string, effectiveUID int) (string, error) {
	raw, err := securefs.LoadPrivate(approvalPath)
	if err != nil {
		return "", fmt.Errorf("operator approval rejected")
	}
	defer securefs.Zero(raw)
	var approval Approval
	if strictJSON(raw, &approval) != nil || approval.SchemaVersion != SchemaVersion {
		return "", fmt.Errorf("operator approval rejected")
	}
	if err := validatePrincipal(approval.BoundaryMode, approval.OperatorUID, approval.RuntimeUID, effectiveUID); err != nil {
		return "", err
	}
	info, err := os.Lstat(approvalPath)
	if err != nil {
		return "", fmt.Errorf("operator approval ownership rejected")
	}
	stat, ok := info.Sys().(*syscall.Stat_t)
	if !ok || int(stat.Uid) != approval.OperatorUID {
		return "", fmt.Errorf("operator approval ownership rejected")
	}
	actual, err := filepath.Abs(executable)
	if err != nil {
		return "", fmt.Errorf("operator executable rejected")
	}
	actual, err = filepath.EvalSymlinks(actual)
	if err != nil || actual != approval.OperatorBinary {
		return "", fmt.Errorf("operator executable rejected")
	}
	digest, err := hashExecutable(actual)
	if err != nil || digest != approval.OperatorBinarySHA256 {
		return "", fmt.Errorf("operator executable rejected")
	}
	_, routerAuth, err := release.LoadApproval(approval.RouterActivationApproval)
	if err != nil {
		return "", fmt.Errorf("router release approval rejected")
	}
	configInfo, err := os.Lstat(routerAuth.ConfigPath)
	if err != nil {
		return "", fmt.Errorf("runtime ownership rejected")
	}
	configStat, ok := configInfo.Sys().(*syscall.Stat_t)
	if !ok || int(configStat.Uid) != approval.RuntimeUID {
		return "", fmt.Errorf("runtime ownership rejected")
	}
	return routerAuth.ConfigPath, nil
}

func CurrentEUID() int { return os.Geteuid() }
