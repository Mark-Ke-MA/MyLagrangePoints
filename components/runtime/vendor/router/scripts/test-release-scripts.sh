#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"

for script in scripts/*.sh; do
  /bin/sh -n "$script"
done

if ./scripts/promote-release.sh >/dev/null 2>&1; then
  echo "empty promotion unexpectedly passed" >&2
  exit 1
fi
if ! /usr/bin/grep -Fq 'codex-owner-policy.$release_id' scripts/promote-release.sh; then
  echo "release-scoped owner-policy helper missing" >&2
  exit 1
fi
if ! /usr/bin/grep -Fq 'codex-permissions.$release_id' scripts/promote-release.sh; then
  echo "release-scoped owner-policy wrapper missing" >&2
  exit 1
fi
if ! /usr/bin/grep -Fq 'core="$release_dir/bin/codex-owner-policy.$release_id"' scripts/codex-permissions.sh; then
  echo "persona release-scoped owner-policy dispatch missing" >&2
  exit 1
fi
if ! /usr/bin/grep -Fq 'case "$expected_schema" in 4|5)' scripts/codex-permissions.sh; then
  echo "owner-policy schema compatibility missing" >&2
  exit 1
fi
if ! /usr/bin/grep -Fq '4|5) expected_database_schema=5' scripts/codex-main-owner.sh; then
  echo "main owner schema-5 dispatch missing" >&2
  exit 1
fi
for required in \
  'extra-readable-roots.txt' \
  'applied-readable-roots.txt' \
  'last-known-good-readable-roots.txt'
do
  if ! /usr/bin/grep -Fq "$required" scripts/codex-permissions.sh; then
    echo "readable owner-policy transaction support missing" >&2
    exit 1
  fi
done
if ./scripts/preflight-release.sh relative /a /b /c persona >/dev/null 2>&1; then
  echo "relative release tool unexpectedly passed" >&2
  exit 1
fi
if ./scripts/approve-and-materialize-release.sh \
  /missing/tool /missing/auth aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa \
  aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa persona >/dev/null 2>&1; then
  echo "implicit release approval unexpectedly passed" >&2
  exit 1
fi
if ./scripts/preflight-launchagent.sh \
  /missing/tool /missing/auth /missing/router /missing/app persona >/dev/null 2>&1; then
  echo "candidate marker unexpectedly bypassed" >&2
  exit 1
fi
if /usr/bin/grep -R -n -E 'launchctl|bootstrap gui|bootout|kickstart|kill |reboot|shutdown' scripts/promote-release.sh scripts/approve-and-materialize-release.sh scripts/preflight-release.sh; then
  echo "offline release script contains live process operation" >&2
  exit 1
fi
echo "release script tests: PASS"
