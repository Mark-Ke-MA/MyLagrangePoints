package control

import (
	"bytes"
	"codex-persona-router/internal/securefs"
	"codex-persona-router/internal/store"
	"encoding/json"
	"fmt"
	"io"
	"strings"
)

type Bindings struct {
	Owners    []store.OwnerBinding    `json:"owners"`
	Endpoints []store.EndpointBinding `json:"endpoints"`
}

func BootstrapFromProtectedFiles(st *store.Store, threadFile, bindingsFile string) error {
	threadRaw, err := securefs.LoadPrivate(threadFile)
	if err != nil {
		return fmt.Errorf("thread bootstrap file rejected")
	}
	defer securefs.Zero(threadRaw)
	bindings, err := LoadBindingsFromProtectedFile(bindingsFile)
	if err != nil {
		return err
	}
	return st.Bootstrap(strings.TrimSpace(string(threadRaw)), bindings.Owners, bindings.Endpoints)
}

func LoadBindingsFromProtectedFile(path string) (Bindings, error) {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return Bindings{}, fmt.Errorf("binding bootstrap file rejected")
	}
	defer securefs.Zero(raw)
	var bindings Bindings
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&bindings) != nil {
		return Bindings{}, fmt.Errorf("binding bootstrap data rejected")
	}
	var extra any
	if decoder.Decode(&extra) != io.EOF {
		return Bindings{}, fmt.Errorf("binding bootstrap data rejected")
	}
	return bindings, nil
}
func Reconcile(st *store.Store, jobID, evidenceToken, disposition string) error {
	if jobID == "" || evidenceToken == "" || disposition == "" {
		return fmt.Errorf("incomplete reconciliation evidence")
	}
	return st.Reconcile(jobID, evidenceToken, disposition)
}
