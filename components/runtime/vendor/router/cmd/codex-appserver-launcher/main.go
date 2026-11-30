package main

import (
	"codex-persona-router/internal/launcher"
	"codex-persona-router/internal/release"
	"flag"
	"fmt"
	"os"
	"syscall"
)

func main() {
	configPath := flag.String("config", "", "protected launcher configuration")
	testOnly := flag.Bool("test-only-gate", false, "explicitly enter locked candidate test mode")
	marker := flag.String("candidate-marker", "", "absolute CANDIDATE_NOT_DEPLOYABLE marker")
	releaseApproval := flag.String("release-approval", "", "protected release activation approval")
	flag.Parse()
	if *configPath == "" || authorizeLauncherMode(*marker, *testOnly, *releaseApproval, *configPath) != nil {
		reject()
	}
	plan, err := launcher.Load(*configPath)
	if err != nil || launcher.InstallCodexConfig(plan) != nil ||
		os.Chdir(plan.Workspace) != nil || launcher.RedirectOutputToNull() != nil {
		reject()
	}
	if err := syscall.Exec(plan.Binary, plan.Args, plan.Env); err != nil {
		reject()
	}
}

func authorizeLauncherMode(marker string, testOnly bool, authorization, configPath string) error {
	candidateRequested := marker != "" || testOnly
	releaseRequested := authorization != ""
	if candidateRequested == releaseRequested {
		return fmt.Errorf("exactly one launcher mode required")
	}
	if candidateRequested {
		return release.AuthorizeCandidate(marker, testOnly)
	}
	executable, err := os.Executable()
	if err != nil {
		return fmt.Errorf("launcher executable rejected")
	}
	return release.AuthorizeLauncher(authorization, executable, configPath)
}

func reject() {
	fmt.Fprintln(os.Stderr, "candidate launcher rejected")
	os.Exit(1)
}
