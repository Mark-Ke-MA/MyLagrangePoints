package main

import (
	"codex-persona-router/internal/release"
	"flag"
	"fmt"
	"os"
)

func main() {
	action := flag.String("action", "", "create, approve, materialize, preflight, snapshot, or verify-snapshot")
	authorization := flag.String("authorization", "", "absolute release authorization path")
	approval := flag.String("approval", "", "absolute activation approval path")
	reviewedAuthorizationSHA256 := flag.String("reviewed-authorization-sha256", "", "operator-reviewed authorization digest")
	reviewedManifestSHA256 := flag.String("reviewed-manifest-sha256", "", "operator-reviewed source manifest digest")
	persona := flag.String("persona", "", "release persona")
	releaseID := flag.String("release-id", "", "reviewed release identifier")
	sourceManifest := flag.String("source-manifest", "", "protected source hash manifest")
	routerBinary := flag.String("router-binary", "", "versioned router binary")
	launcherBinary := flag.String("launcher-binary", "", "versioned app-server launcher")
	releaseToolBinary := flag.String("release-tool-binary", "", "versioned release tool")
	configPath := flag.String("config", "", "protected router config")
	launcherConfigPath := flag.String("launcher-config", "", "protected launcher config")
	stateDir := flag.String("state-dir", "", "protected persona state directory")
	outputDir := flag.String("output-dir", "", "private materialization directory")
	labelSuffix := flag.String("label-suffix", "", "LaunchAgent label suffix")
	routerPlist := flag.String("router-plist", "", "materialized router plist")
	appServerPlist := flag.String("appserver-plist", "", "materialized app-server plist")
	snapshotID := flag.String("snapshot-id", "", "offline state snapshot identifier")
	snapshotPath := flag.String("snapshot-path", "", "protected state snapshot path")
	flag.Parse()

	var err error
	switch *action {
	case "create":
		err = release.CreateAuthorization(*authorization, release.CreateOptions{
			Persona: *persona, ReleaseID: *releaseID, SourceManifest: *sourceManifest,
			RouterBinary: *routerBinary, LauncherBinary: *launcherBinary,
			ReleaseToolBinary: *releaseToolBinary, ConfigPath: *configPath,
			LauncherConfigPath: *launcherConfigPath, StateDir: *stateDir,
		})
	case "approve":
		err = release.CreateApproval(*approval, *authorization, *reviewedAuthorizationSHA256, *reviewedManifestSHA256)
	case "materialize":
		_, err = release.Materialize(*approval, *outputDir, *labelSuffix)
	case "preflight":
		err = release.Preflight(*approval, release.Materialized{
			RouterPath: *routerPlist, AppServerPath: *appServerPlist,
		}, *labelSuffix)
	case "snapshot":
		_, err = release.SnapshotState(*approval, *snapshotID)
	case "verify-snapshot":
		err = release.VerifyStateSnapshot(*approval, *snapshotPath)
	default:
		err = fmt.Errorf("release action rejected")
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "release request rejected")
		os.Exit(1)
	}
	fmt.Println("release request completed")
}
