#!/bin/sh
set -eu

PATH=/usr/bin:/bin
export PATH
umask 077

reject() {
  echo "owner permission change rejected" >&2
  exit 1
}

usage() {
  cat >&2 <<'EOF'
usage:
  codex-permissions check --persona PERSONA
  codex-permissions diff --persona PERSONA
  codex-permissions apply --persona PERSONA
EOF
  exit 2
}

valid_persona() {
  case "$1" in
    ""|*[!A-Za-z0-9_-]*) return 1 ;;
    *) [ "${#1}" -le 64 ] ;;
  esac
}

action=${1-}
case "$action" in check|diff|apply) shift ;; *) usage ;; esac
[ "${1-}" = "--persona" ] && [ "$#" -eq 2 ] || usage
persona=$2
valid_persona "$persona" || usage

home=$(/usr/bin/dscl . -read "/Users/$(/usr/bin/id -un)" NFSHomeDirectory 2>/dev/null |
  /usr/bin/awk '{print $2}')
[ -n "$home" ] && [ "$home" = "$HOME" ] || reject

policy_parent="$home/.codex-owner-policy"
policy_root="$policy_parent/$persona"
draft="$policy_root/extra-writable-roots.txt"
applied="$policy_root/applied-roots.txt"
last_good="$policy_root/last-known-good-roots.txt"
readable_draft="$policy_root/extra-readable-roots.txt"
readable_applied="$policy_root/applied-readable-roots.txt"
readable_last_good="$policy_root/last-known-good-readable-roots.txt"
router_label="com.owner.codex.router.$persona"
appserver_label="com.owner.codex.appserver.$persona"
domain="gui/$(/usr/bin/id -u)"
router_plist="$home/Library/LaunchAgents/$router_label.plist"
appserver_plist="$home/Library/LaunchAgents/$appserver_label.plist"
status_tool="$home/.codex-router/project/scripts/content-free-status.sh"
control_socket="$home/.codex-homes/$persona/app-server-control/app-server-control.sock"

for dir in "$policy_parent" "$policy_root" "$policy_parent/bin"; do
  [ -d "$dir" ] && [ ! -L "$dir" ] &&
    [ "$(/usr/bin/stat -f '%Lp' "$dir")" = 700 ] || reject
done
for file in "$draft" "$applied" "$readable_draft" "$readable_applied"; do
  [ -f "$file" ] && [ ! -L "$file" ] || reject
done
for file in "$draft" "$applied" "$readable_draft" "$readable_applied"; do
  [ "$(/usr/bin/stat -f '%Lp' "$file")" = 600 ] || reject
done

for file in "$router_plist" "$appserver_plist" "$status_tool"; do
  [ -f "$file" ] && [ ! -L "$file" ] || reject
done
[ -x "$status_tool" ] || reject
release_approval=$(/usr/bin/plutil -extract ProgramArguments.6 raw -o - "$router_plist" 2>/dev/null) ||
  reject
case "$release_approval" in
  "$home/.codex-router/releases/$persona/"*/activation-approval.json) ;;
  *) reject ;;
esac
[ -f "$release_approval" ] && [ ! -L "$release_approval" ] &&
  [ "$(/usr/bin/stat -f '%Lp' "$release_approval")" = 600 ] || reject
release_dir=$(CDPATH= cd -- "$(/usr/bin/dirname "$release_approval")" && pwd) || reject
release_id=$(/usr/bin/basename "$release_dir")
core="$release_dir/bin/codex-owner-policy.$release_id"
[ -f "$core" ] && [ ! -L "$core" ] && [ -x "$core" ] &&
  [ "$(/usr/bin/stat -f '%Lp' "$core")" = 500 ] || reject

if [ "$action" = "check" ]; then
  exec "$core" --action check --persona "$persona"
fi
if [ "$action" = "diff" ]; then
  exec "$core" --action diff --persona "$persona"
fi

"$core" --action check --persona "$persona" >/dev/null || reject
changes=$("$core" --action diff --persona "$persona") || reject
printf '%s\n' "$changes"
if printf '%s\n' "$changes" | /usr/bin/grep -Fqx "owner_policy_diff=none"; then
  echo "owner_policy=unchanged"
  exit 0
fi

[ -t 0 ] || {
  echo "interactive confirmation requires a terminal" >&2
  exit 2
}
echo "This will briefly stop $router_label and $appserver_label."
printf 'Type "APPLY %s" to continue: ' "$persona"
IFS= read -r confirmation
[ "$confirmation" = "APPLY $persona" ] || reject

read_status() {
  "$status_tool" --persona "$persona" 2>/dev/null
}

expected_schema=$(read_status | /usr/bin/awk -F= '$1 == "schema_version" {print $2; exit}')
case "$expected_schema" in 4|5) ;; *) reject ;; esac

status_is_quiescent() {
  status=$(read_status) || return 1
  for expected in \
    "appserver_loaded=true" \
    "router_loaded=true" \
    "router_ready=true" \
    "database_present=true" \
    "sqlite_quick_check=ok" \
    "schema_version=$expected_schema" \
    "nonterminal_jobs=0" \
    "undelivered_outbox=0" \
    "activity_rows=0" \
    "main_present=true"
  do
    printf '%s\n' "$status" | /usr/bin/grep -Fqx "$expected" || return 1
  done
}

service_pid() {
  /bin/launchctl print "$domain/$1" 2>/dev/null |
    /usr/bin/awk '$1 == "pid" && $2 == "=" { print $3; exit }'
}

wait_pid_exit() {
  pid=$1
  seconds=$2
  deadline=$(( $(/bin/date '+%s') + seconds ))
  while /bin/kill -0 "$pid" 2>/dev/null; do
    [ "$(/bin/date '+%s')" -lt "$deadline" ] || return 1
    /bin/sleep 1
  done
}

atomic_copy() {
  source=$1
  target=$2
  temp=$policy_root/.policy-copy-$$
  [ ! -e "$temp" ] && [ ! -L "$temp" ] || return 1
  /bin/cp "$source" "$temp" || return 1
  /bin/chmod 600 "$temp" || return 1
  /bin/mv -f "$temp" "$target" || return 1
}

status_is_quiescent || reject
router_pid=$(service_pid "$router_label")
appserver_pid=$(service_pid "$appserver_label")
case "$router_pid:$appserver_pid" in
  *[!0-9:]*|:*|*:) reject ;;
esac
atomic_copy "$applied" "$last_good" || reject
atomic_copy "$readable_applied" "$readable_last_good" || reject

router_stopped=false
appserver_stopped=false
policy_changed=false
complete=false

recover() {
  [ "$complete" = true ] && return
  echo "Permission apply did not complete; restoring the previous applied policy." >&2
  if /bin/launchctl print "$domain/$router_label" >/dev/null 2>&1; then
    /bin/launchctl bootout "$domain/$router_label" >/dev/null 2>&1 || true
  fi
  if /bin/launchctl print "$domain/$appserver_label" >/dev/null 2>&1; then
    /bin/launchctl bootout "$domain/$appserver_label" >/dev/null 2>&1 || true
  fi
  if [ "$policy_changed" = true ]; then
    atomic_copy "$last_good" "$applied" &&
      atomic_copy "$readable_last_good" "$readable_applied" || {
      echo "Previous policy restore failed; services remain stopped." >&2
      return
    }
    "$core" --action install --persona "$persona" \
      --release-approval "$release_approval" >/dev/null 2>&1 || {
      echo "Previous active config restore failed; services remain stopped." >&2
      return
    }
  fi
  /bin/launchctl bootstrap "$domain" "$appserver_plist" >/dev/null 2>&1 || true
  deadline=$(( $(/bin/date '+%s') + 45 ))
  while [ ! -S "$control_socket" ] && [ "$(/bin/date '+%s')" -lt "$deadline" ]; do
    /bin/sleep 1
  done
  /bin/launchctl bootstrap "$domain" "$router_plist" >/dev/null 2>&1 || true
}
trap recover EXIT
trap 'exit 130' HUP INT TERM

echo "Stopping Router; already accepted work may drain for up to 120 seconds."
/bin/launchctl bootout "$domain/$router_label" || reject
router_stopped=true
wait_pid_exit "$router_pid" 150 || {
  echo "Router exit could not be proven; policy was not changed." >&2
  exit 1
}

/bin/launchctl bootout "$domain/$appserver_label" || reject
appserver_stopped=true
wait_pid_exit "$appserver_pid" 45 || {
  echo "App-server exit could not be proven; policy was not changed." >&2
  exit 1
}

policy_changed=true
"$core" --action apply --persona "$persona" >/dev/null || reject
"$core" --action install --persona "$persona" \
  --release-approval "$release_approval" >/dev/null || reject

/bin/launchctl bootstrap "$domain" "$appserver_plist"
deadline=$(( $(/bin/date '+%s') + 60 ))
while [ ! -S "$control_socket" ]; do
  [ "$(/bin/date '+%s')" -lt "$deadline" ] || {
    echo "App-server readiness was not restored." >&2
    exit 1
  }
  /bin/sleep 1
done

/bin/launchctl bootstrap "$domain" "$router_plist"
deadline=$(( $(/bin/date '+%s') + 90 ))
while ! status_is_quiescent; do
  [ "$(/bin/date '+%s')" -lt "$deadline" ] || {
    echo "Router readiness was not restored." >&2
    exit 1
  }
  /bin/sleep 1
done

complete=true
trap - EXIT HUP INT TERM
echo "owner_policy=complete"
echo "persona=$persona"
echo "router_ready=true"
