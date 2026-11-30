#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
go_bin=${GO_BIN:-/opt/homebrew/bin/go}

persona=
release_id=
config=
launcher_config=
state_dir=
while [ "$#" -gt 0 ]; do
  case "$1" in
    --persona) persona=${2-}; shift 2 ;;
    --release-id) release_id=${2-}; shift 2 ;;
    --config) config=${2-}; shift 2 ;;
    --launcher-config) launcher_config=${2-}; shift 2 ;;
    --state-dir) state_dir=${2-}; shift 2 ;;
    *) echo "promotion rejected" >&2; exit 2 ;;
  esac
done

case "$persona" in ""|*[!A-Za-z0-9_-]*) echo "promotion rejected" >&2; exit 2 ;; esac
case "$release_id" in ""|*[!A-Za-z0-9._-]*) echo "promotion rejected" >&2; exit 2 ;; esac
for path in "$config" "$launcher_config" "$state_dir"; do
  case "$path" in /*) ;; *) echo "promotion rejected" >&2; exit 2 ;; esac
done

test -x "$go_bin"
test -f "$root/CANDIDATE_NOT_DEPLOYABLE"
home=$(/usr/bin/dscl . -read "/Users/$(/usr/bin/id -un)" NFSHomeDirectory 2>/dev/null | /usr/bin/awk '{print $2}')
test -n "$home"
release_parent="$home/.codex-router/releases/$persona"
release_dir="$release_parent/$release_id"
test -d "$release_parent"
test "$(/usr/bin/stat -f '%Lp' "$release_parent")" = 700
test ! -e "$release_dir"
/bin/mkdir "$release_dir"
/bin/chmod 700 "$release_dir"
complete=false
cleanup() {
  if [ "$complete" != true ]; then
    /bin/rm -rf -- "$release_dir"
  fi
}
trap cleanup EXIT HUP INT TERM

bin_dir="$release_dir/bin"
/bin/mkdir "$bin_dir"
/bin/chmod 700 "$bin_dir"
router="$bin_dir/codex-persona-router.$release_id"
launcher="$bin_dir/codex-appserver-launcher.$release_id"
release_tool="$bin_dir/codex-release-tool.$release_id"
owner_policy="$bin_dir/codex-owner-policy.$release_id"
permissions_wrapper="$bin_dir/codex-permissions.$release_id"

cd "$root"
CGO_ENABLED=1 "$go_bin" build -mod=vendor -trimpath -o "$router" ./cmd/codex-persona-router
CGO_ENABLED=1 "$go_bin" build -mod=vendor -trimpath -o "$launcher" ./cmd/codex-appserver-launcher
CGO_ENABLED=1 "$go_bin" build -mod=vendor -trimpath -o "$release_tool" ./cmd/codex-release-tool
CGO_ENABLED=1 "$go_bin" build -mod=vendor -trimpath -o "$owner_policy" ./cmd/codex-owner-policy
/bin/chmod 500 "$router" "$launcher" "$release_tool" "$owner_policy"
/usr/bin/install -m 500 "$root/scripts/codex-permissions.sh" "$permissions_wrapper"

source_manifest="$release_dir/source-manifest.sha256"
{
  /usr/bin/find cmd internal scripts launchd -type f -print
  /usr/bin/find . -maxdepth 1 -type f \( -name 'go.mod' -o -name 'go.sum' \) -print
  /usr/bin/find vendor -type f -print
} | LC_ALL=C /usr/bin/sort | while IFS= read -r source; do
  /usr/bin/shasum -a 256 "$source"
done >"$source_manifest"
/bin/chmod 600 "$source_manifest"

authorization="$release_dir/release-authorization.json"
"$release_tool" \
  --action create \
  --authorization "$authorization" \
  --persona "$persona" \
  --release-id "$release_id" \
  --source-manifest "$source_manifest" \
  --router-binary "$router" \
  --launcher-binary "$launcher" \
  --release-tool-binary "$release_tool" \
  --config "$config" \
  --launcher-config "$launcher_config" \
  --state-dir "$state_dir"

complete=true
trap - EXIT HUP INT TERM
echo "release artifact created"
