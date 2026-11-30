#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ -e "$root/CANDIDATE_NOT_DEPLOYABLE" ]; then
  echo "preflight rejected: candidate live gates remain open" >&2
  exit 1
fi
if [ "$#" -ne 5 ]; then
  echo "preflight rejected: structured release inputs required" >&2
  exit 1
fi
exec "$root/scripts/preflight-release.sh" "$@"
