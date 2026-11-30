package main

import (
	"codex-persona-router/internal/launcher"
	"codex-persona-router/internal/ownerpolicy"
	"codex-persona-router/internal/release"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
)

var personaPattern = regexp.MustCompile(`\A[A-Za-z0-9][A-Za-z0-9_-]{0,63}\z`)

func run(args []string) error {
	flags := flag.NewFlagSet("codex-owner-policy", flag.ContinueOnError)
	flags.SetOutput(os.Stderr)
	action := flags.String("action", "", "check, diff, apply, or install")
	persona := flags.String("persona", "", "persona name")
	releaseApproval := flags.String("release-approval", "", "active immutable release approval")
	if err := flags.Parse(args); err != nil || flags.NArg() != 0 ||
		(*action != "check" && *action != "diff" && *action != "apply" && *action != "install") ||
		(*action == "install") != (*releaseApproval != "") ||
		!personaPattern.MatchString(*persona) {
		return fmt.Errorf("owner policy request rejected")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return fmt.Errorf("owner policy request rejected")
	}
	home, err = filepath.EvalSymlinks(home)
	if err != nil || !filepath.IsAbs(home) {
		return fmt.Errorf("owner policy request rejected")
	}
	policyRoot := filepath.Join(home, ".codex-owner-policy", *persona)
	writableDraft := filepath.Join(policyRoot, "extra-writable-roots.txt")
	writableApplied := filepath.Join(policyRoot, "applied-roots.txt")
	readableDraft := filepath.Join(policyRoot, "extra-readable-roots.txt")
	readableApplied := filepath.Join(policyRoot, "applied-readable-roots.txt")
	switch *action {
	case "check":
		policy, err := ownerpolicy.LoadPolicy(
			writableDraft, readableDraft, home, policyRoot,
		)
		if err != nil {
			return err
		}
		fmt.Fprintf(os.Stdout,
			"owner_policy=valid\npersona=%s\nroot_count=%d\nwritable_root_count=%d\nreadable_root_count=%d\n",
			*persona, len(policy.Writable)+len(policy.Readable), len(policy.Writable), len(policy.Readable),
		)
	case "diff":
		changes, err := ownerpolicy.Diff(
			writableDraft, writableApplied, readableDraft, readableApplied, home, policyRoot,
		)
		if err != nil {
			return err
		}
		if len(changes) == 0 {
			fmt.Fprintln(os.Stdout, "owner_policy_diff=none")
			return nil
		}
		fmt.Fprintln(os.Stdout, "owner_policy_diff=present")
		for _, change := range changes {
			prefix := "-"
			if change.Added {
				prefix = "+"
			}
			fmt.Fprintf(os.Stdout, "%s %s %s\n", prefix, change.Access, change.Path)
		}
	case "apply":
		if err := ownerpolicy.Apply(
			writableDraft, writableApplied, readableDraft, readableApplied, home, policyRoot,
		); err != nil {
			return err
		}
		fmt.Fprintf(os.Stdout, "owner_policy=applied\npersona=%s\n", *persona)
	case "install":
		_, auth, err := release.LoadApproval(*releaseApproval)
		if err != nil || auth.Persona != *persona || auth.OwnerPolicy != writableApplied {
			return fmt.Errorf("owner policy install rejected")
		}
		if err := launcher.InstallCodexConfig(launcher.Plan{
			UserConfigSeedSource: auth.CodexUserConfigSeed,
			UserConfigTarget:     filepath.Join(auth.CodexHome, "config.toml"),
			UserConfigBackupTarget: filepath.Join(
				policyRoot, "config-backups", auth.ReleaseID+".toml",
			),
			RuntimePolicySource: auth.CodexRuntimePolicy,
		}); err != nil {
			return fmt.Errorf("owner policy install rejected")
		}
		if err := release.InstallAppServerLaunchAgent(*releaseApproval); err != nil {
			return fmt.Errorf("owner policy install rejected")
		}
		fmt.Fprintf(os.Stdout, "owner_policy=installed\npersona=%s\n", *persona)
	}
	return nil
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, "owner policy request rejected")
		os.Exit(1)
	}
}
