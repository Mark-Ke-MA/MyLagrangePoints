#!/bin/sh
set -eu

if [ "$#" -ne 6 ] || [ "$1" != "--approve-reviewed-release" ]; then
  echo "release approval rejected" >&2
  exit 2
fi
tool=$2
authorization=$3
reviewed_authorization_sha256=$4
reviewed_manifest_sha256=$5
persona=$6
for path in "$tool" "$authorization"; do
  case "$path" in /*) ;; *) echo "release approval rejected" >&2; exit 2 ;; esac
done
for digest in "$reviewed_authorization_sha256" "$reviewed_manifest_sha256"; do
  case "$digest" in
    *[!0-9a-f]*|"") echo "release approval rejected" >&2; exit 2 ;;
  esac
  [ "${#digest}" -eq 64 ]
done
test -x "$tool"
release_dir=$(CDPATH= cd -- "$(dirname -- "$authorization")" && pwd)
test "$authorization" = "$release_dir/release-authorization.json"
approval="$release_dir/activation-approval.json"
launchd_dir="$release_dir/launchd"

"$tool" \
  --action approve \
  --authorization "$authorization" \
  --approval "$approval" \
  --reviewed-authorization-sha256 "$reviewed_authorization_sha256" \
  --reviewed-manifest-sha256 "$reviewed_manifest_sha256"
"$tool" \
  --action materialize \
  --approval "$approval" \
  --output-dir "$launchd_dir" \
  --label-suffix "$persona"
"$tool" \
  --action preflight \
  --approval "$approval" \
  --router-plist "$launchd_dir/com.owner.codex.router.$persona.plist" \
  --appserver-plist "$launchd_dir/com.owner.codex.appserver.$persona.plist" \
  --label-suffix "$persona"
echo "release approval materialized"
