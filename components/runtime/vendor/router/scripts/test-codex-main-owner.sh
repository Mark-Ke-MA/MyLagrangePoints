#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
tool="$root/scripts/codex-main-owner.sh"

expect_rejected() {
  if "$tool" "$@" >/dev/null 2>&1; then
    echo "owner wrapper negative test unexpectedly passed" >&2
    exit 1
  fi
}

expect_rejected
expect_rejected status
expect_rejected check
expect_rejected check --persona '../escape'
expect_rejected check --persona test-beta --yes
expect_rejected initialize
expect_rejected initialize --persona '../escape'
expect_rejected initialize --persona test-beta --operation-id '../escape'
expect_rejected initialize --persona test-beta --operation-id 'contains space'
expect_rejected rotate
expect_rejected rotate --persona '../escape'
expect_rejected rotate --persona 'contains space'
expect_rejected rotate --persona test-beta --operation-id forbidden
expect_rejected rollback --persona test-beta
expect_rejected rollback --persona test-beta --operation-id '../escape'
expect_rejected rollback --persona test-beta --operation-id 'contains space'
expect_rejected rotate --persona test-beta --unknown

/bin/sh -n "$tool"
if /usr/bin/grep -n -E '(^|[[:space:]])(eval|source|sudo|su|pkill|killall)([[:space:]]|$)' "$tool"; then
  echo "unsafe owner wrapper primitive found" >&2
  exit 1
fi
if /usr/bin/grep -n -E '(^|[[:space:]])rm([[:space:]]|$)' "$tool"; then
  echo "owner wrapper may not delete paths" >&2
  exit 1
fi

echo "owner_wrapper_tests=pass"
