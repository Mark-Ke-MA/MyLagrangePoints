#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
go_bin=${GO_BIN:-/opt/homebrew/bin/go}
gofmt_bin=${GOFMT_BIN:-/opt/homebrew/bin/gofmt}
test -x "$go_bin"
test -x "$gofmt_bin"
unformatted=$("$gofmt_bin" -l cmd internal)
test -z "$unformatted"
./scripts/test-release-scripts.sh
./scripts/test-codex-main-owner.sh
CGO_ENABLED=1 "$go_bin" test -mod=vendor -count=1 ./...
CGO_ENABLED=1 "$go_bin" vet -mod=vendor ./...
CGO_ENABLED=1 "$go_bin" test -mod=vendor -race -count=1 ./...
build_dir=$(mktemp -d)
trap 'rm -rf "$build_dir"' EXIT
CGO_ENABLED=1 "$go_bin" build -mod=vendor -o "$build_dir/router" ./cmd/codex-persona-router
CGO_ENABLED=1 "$go_bin" build -mod=vendor -o "$build_dir/appserver-launcher" ./cmd/codex-appserver-launcher
CGO_ENABLED=1 "$go_bin" build -mod=vendor -o "$build_dir/release-tool" ./cmd/codex-release-tool
CGO_ENABLED=1 "$go_bin" build -mod=vendor -o "$build_dir/main-control" ./cmd/codex-main-control
CGO_ENABLED=1 "$go_bin" build -mod=vendor -o "$build_dir/owner-policy" ./cmd/codex-owner-policy
test -x "$build_dir/router"
test -x "$build_dir/appserver-launcher"
test -x "$build_dir/release-tool"
test -x "$build_dir/main-control"
test -x "$build_dir/owner-policy"
canary=PHASE_B_SYNTHETIC_DISCLOSURE_CANARY
release_error=$("$build_dir/release-tool" --action create --config "/tmp/$canary" 2>&1 || true)
router_error=$("$build_dir/router" --action serve --config "/tmp/$canary" --release-approval "/tmp/$canary" 2>&1 || true)
launcher_error=$("$build_dir/appserver-launcher" --config "/tmp/$canary" --release-approval "/tmp/$canary" 2>&1 || true)
control_error=$("$build_dir/main-control" --action rotate --request-file "/tmp/$canary" --operator-approval "/tmp/$canary" 2>&1 || true)
policy_error=$("$build_dir/owner-policy" --action check --persona "../$canary" 2>&1 || true)
for output in "$release_error" "$router_error" "$launcher_error" "$control_error" "$policy_error"; do
  if printf '%s' "$output" | grep -q "$canary"; then
    echo "synthetic disclosure check failed" >&2; exit 1
  fi
done
[ "$release_error" = "release request rejected" ]
[ "$router_error" = "candidate request rejected" ]
[ "$launcher_error" = "candidate launcher rejected" ]
case "$control_error" in
  'main control request rejected (stage: '*) ;;
  *) exit 1 ;;
esac
[ "$policy_error" = "owner policy request rejected" ]
if grep -R -n -E '\.openclaw|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|Bearer [A-Za-z0-9]|(token|secret|password)[[:space:]]*[:=][[:space:]]*"[^"]+"' --include='*.go' --include='*.json' --include='*.plist' cmd internal config.example.json launcher-config.example.json launchd; then
  echo "static sensitive-path scan failed" >&2; exit 1
fi
if grep -R -n -E '(log|fmt)\.(Print|Printf|Println).*(payload|message|thread|turn|owner|chat|session|token)' --include='*.go' cmd internal; then
  echo "unsafe logging scan failed" >&2; exit 1
fi
fixed_urls=$(grep -R -n -E 'https?://|ws://' --include='*.go' cmd internal | grep -v '_test.go:' || true)
if [ -n "$fixed_urls" ] && printf '%s\n' "$fixed_urls" | grep -Ev 'https://api\.telegram\.org|https://open\.feishu\.cn|https://accounts\.feishu\.cn|ws://codex-app-server/rpc|http://www\.apple\.com/DTDs/PropertyList-1\.0\.dtd'; then
  echo "unapproved fixed network host failed" >&2; exit 1
fi
if grep -R -n '\.log</string>' launchd; then
  echo "raw persistent LaunchAgent output path failed" >&2; exit 1
fi
if grep -R -n -E 'ProgramArguments.*(/bin/(sh|bash|zsh)|/usr/bin/env)|--test-only-gate.*--release-approval' --include='*.go' internal/release cmd/codex-release-tool; then
  echo "release materialization shell/gate scan failed" >&2; exit 1
fi
grep -q '<string>/dev/null</string>' launchd/com.owner.codex.router.PERSONA.plist.template
grep -q '<string>/dev/null</string>' launchd/com.owner.codex.appserver.PERSONA.plist.template
if ./scripts/preflight-launchagent.sh launchd/com.owner.codex.router.PERSONA.plist.template >/dev/null 2>&1; then
  echo "candidate LaunchAgent preflight unexpectedly passed" >&2; exit 1
fi
if ./scripts/preflight-launchagent.sh launchd/com.owner.codex.appserver.PERSONA.plist.template >/dev/null 2>&1; then
  echo "candidate app-server LaunchAgent preflight unexpectedly passed" >&2; exit 1
fi
echo "acceptance: PASS"
echo "packages: all offline tests, vet, race and build passed"
echo "scans: forbidden path, credential literal, logging, raw output and fixed-host allowlist passed"
