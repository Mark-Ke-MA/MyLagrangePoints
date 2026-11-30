#!/bin/sh
set -eu

PATH=/usr/bin:/bin
export PATH
umask 077

reject() {
  echo "owner main control rejected" >&2
  exit 1
}

usage() {
  cat >&2 <<'EOF'
usage:
  codex-main check --persona PERSONA
  codex-main initialize --persona PERSONA [--operation-id OPERATION_ID] [--yes]
  codex-main rotate --persona PERSONA [--yes]
  codex-main rollback --persona PERSONA --operation-id OPERATION_ID [--yes]
EOF
  exit 2
}

valid_persona() {
  case "$1" in
    ""|*[!A-Za-z0-9_-]*) return 1 ;;
    *) [ "${#1}" -le 64 ] ;;
  esac
}

valid_release_id() {
  case "$1" in
    ""|*[!A-Za-z0-9._-]*) return 1 ;;
    *) [ "${#1}" -le 128 ] ;;
  esac
}

valid_operation_id() {
  case "$1" in
    ""|*[!A-Za-z0-9_-]*) return 1 ;;
    *) [ "${#1}" -le 128 ] ;;
  esac
}

action=${1-}
case "$action" in
  check|initialize|rotate|rollback) shift ;;
  *) usage ;;
esac

persona=
operation_id=
assume_yes=false
while [ "$#" -gt 0 ]; do
  case "$1" in
    --persona)
      [ "$#" -ge 2 ] || usage
      persona=$2
      shift 2
      ;;
    --operation-id)
      [ "$#" -ge 2 ] || usage
      operation_id=$2
      shift 2
      ;;
    --yes)
      assume_yes=true
      shift
      ;;
    *)
      usage
      ;;
  esac
done

valid_persona "$persona" || usage
if [ "$action" = "rollback" ]; then
  valid_operation_id "$operation_id" || usage
elif [ "$action" = "initialize" ]; then
  if [ -n "$operation_id" ]; then
    valid_operation_id "$operation_id" || usage
  fi
elif [ -n "$operation_id" ]; then
  usage
fi
if [ "$action" = "check" ] && [ "$assume_yes" = true ]; then
  usage
fi

home=$(/usr/bin/dscl . -read "/Users/$(/usr/bin/id -un)" NFSHomeDirectory 2>/dev/null |
  /usr/bin/awk '{print $2}')
[ -n "$home" ] || reject
[ "$home" = "$HOME" ] || reject

label="com.owner.codex.router.$persona"
domain="gui/$(/usr/bin/id -u)"
plist="$home/Library/LaunchAgents/$label.plist"
project="$home/.codex-router/project"
status_tool="$project/scripts/content-free-status.sh"
control_root="$home/.codex-router/operator-control/$persona"
request_dir="$control_root/requests"
initial_bindings="$control_root/initial-bindings.json"

for path in "$plist" "$status_tool"; do
  [ -f "$path" ] && [ ! -L "$path" ] || reject
done
[ -x "$status_tool" ] || reject
[ -d "$control_root" ] && [ ! -L "$control_root" ] || reject
[ -d "$request_dir" ] && [ ! -L "$request_dir" ] || reject
[ "$(/usr/bin/stat -f '%Lp' "$control_root")" = 700 ] || reject
[ "$(/usr/bin/stat -f '%Lp' "$request_dir")" = 700 ] || reject

router_binary=$(/usr/bin/plutil -extract ProgramArguments.0 raw -o - "$plist" 2>/dev/null) ||
  reject
case "$router_binary" in
  "$home/.codex-router/releases/$persona/"*/bin/codex-persona-router.*) ;;
  *) reject ;;
esac
release_dir=$(CDPATH= cd -- "$(dirname -- "$(dirname -- "$router_binary")")" && pwd)
release_id=${release_dir##*/}
valid_release_id "$release_id" || reject
[ "$router_binary" = "$release_dir/bin/codex-persona-router.$release_id" ] || reject
release_authorization="$release_dir/release-authorization.json"
[ -f "$release_authorization" ] && [ ! -L "$release_authorization" ] || reject
authorization_schema=$(/usr/bin/plutil -extract schema_version raw -o - "$release_authorization" 2>/dev/null) || reject
case "$authorization_schema" in
  3) expected_database_schema=4 ;;
  4|5) expected_database_schema=5 ;;
  *) reject ;;
esac

operator_dir="$control_root/$release_id"
operator="$operator_dir/codex-main-control.$release_id"
approval="$operator_dir/manual-owner-approval.json"
for path in "$operator" "$approval"; do
  [ -f "$path" ] && [ ! -L "$path" ] || reject
done
[ -x "$operator" ] || reject
[ "$(/usr/bin/stat -f '%Lp' "$operator")" = 500 ] || reject
[ "$(/usr/bin/stat -f '%Lp' "$approval")" = 600 ] || reject

read_status() {
  "$status_tool" --persona "$persona" 2>/dev/null
}

status_is_quiescent() {
  status=$(read_status) || return 1
  for expected in \
    "appserver_loaded=true" \
    "router_loaded=true" \
    "router_release=$release_id" \
    "router_ready=true" \
    "database_present=true" \
    "sqlite_quick_check=ok" \
    "schema_version=$expected_database_schema" \
    "nonterminal_jobs=0" \
    "undelivered_outbox=0" \
    "activity_rows=0"
  do
    printf '%s\n' "$status" | /usr/bin/grep -Fqx "$expected" || return 1
  done
}

status_is_initializable() {
  status=$(read_status) || return 1
  for expected in \
    "appserver_loaded=true" \
    "router_loaded=false" \
    "router_release=$release_id" \
    "router_ready=false"
  do
    printf '%s\n' "$status" | /usr/bin/grep -Fqx "$expected" || return 1
  done
  if printf '%s\n' "$status" | /usr/bin/grep -Fqx "database_present=false"; then
    return 0
  fi
  if printf '%s\n' "$status" | /usr/bin/grep -Fqx "schema_version=0"; then
    printf '%s\n' "$status" | /usr/bin/grep -Fqx "sqlite_quick_check=ok" &&
      printf '%s\n' "$status" | /usr/bin/grep -Fqx "unversioned_table_count=0"
    return
  fi
  for expected in \
    "database_present=true" \
    "sqlite_quick_check=ok" \
    "schema_version=$expected_database_schema" \
    "nonterminal_jobs=0" \
    "undelivered_outbox=0" \
    "activity_rows=0"
  do
    printf '%s\n' "$status" | /usr/bin/grep -Fqx "$expected" || return 1
  done
  return 0
}

if [ "$action" = "initialize" ]; then
  [ -f "$initial_bindings" ] && [ ! -L "$initial_bindings" ] || reject
  [ "$(/usr/bin/stat -f '%Lp' "$initial_bindings")" = 600 ] || reject
  status_is_initializable || reject
else
  status_is_quiescent || reject
fi

if [ "$action" = "check" ]; then
  echo "owner_main_control=ready"
  echo "persona=$persona"
  echo "router_release=$release_id"
  echo "router_ready=true"
  exit 0
fi

if [ "$action" = "rotate" ]; then
  stamp=$(/bin/date -u '+%Y%m%dT%H%M%SZ')
  operation_id="owner-rotate-$stamp-$$"
elif [ "$action" = "initialize" ] && [ -z "$operation_id" ]; then
  stamp=$(/bin/date -u '+%Y%m%dT%H%M%SZ')
  operation_id="owner-initialize-$stamp-$$"
fi
valid_operation_id "$operation_id" || reject

if [ "$assume_yes" != true ]; then
  [ -t 0 ] || {
    echo "interactive confirmation requires a terminal" >&2
    exit 2
  }
  verb=$(printf '%s' "$action" | /usr/bin/tr '[:lower:]' '[:upper:]')
  if [ "$action" = "initialize" ]; then
    echo "This will create generation 1 protected main for $persona and start its Router."
  else
    echo "This will briefly stop $label and $action its protected main."
  fi
  printf 'Type "%s %s" to continue: ' "$verb" "$persona"
  IFS= read -r confirmation
  [ "$confirmation" = "$verb $persona" ] || reject
fi

request="$request_dir/$action-$operation_id.json"
case "$request" in "$request_dir/"*) ;; *) reject ;; esac
if [ -e "$request" ]; then
  [ "$action" = "initialize" ] || reject
  [ -f "$request" ] && [ ! -L "$request" ] || reject
  [ "$(/usr/bin/stat -f '%Lp' "$request")" = 600 ] || reject
  expected_request=$(/usr/bin/printf '{"operation_id":"%s"}' "$operation_id")
  actual_request=$(/bin/cat "$request") || reject
  [ "$actual_request" = "$expected_request" ] || reject
else
  [ ! -L "$request" ] || reject
  (set -C; /usr/bin/printf '{"operation_id":"%s"}\n' "$operation_id" >"$request") ||
    reject
  /bin/chmod 600 "$request"
fi

old_pid=
if [ "$action" != "initialize" ]; then
  old_pid=$(/bin/launchctl print "$domain/$label" 2>/dev/null |
    /usr/bin/awk '$1 == "pid" && $2 == "=" { print $3; exit }')
  case "$old_pid" in ""|*[!0-9]*) reject ;; esac
fi

router_stopped=false
recover_router() {
  if [ "$router_stopped" = true ]; then
    if /bin/kill -0 "$old_pid" 2>/dev/null; then
      echo "Router remains in drain; refusing to start a competing process." >&2
      return
    fi
    /bin/launchctl bootstrap "$domain" "$plist" >/dev/null 2>&1 || true
  fi
}
trap recover_router EXIT
trap 'exit 130' HUP INT TERM

if [ "$action" != "initialize" ]; then
  echo "Stopping Router; already accepted work may drain for up to 120 seconds."
  router_stopped=true
  /bin/launchctl bootout "$domain/$label" || reject

  deadline=$(( $(/bin/date '+%s') + 150 ))
  while /bin/kill -0 "$old_pid" 2>/dev/null; do
    [ "$(/bin/date '+%s')" -lt "$deadline" ] || {
      echo "Router exit could not be proven; operator was not run." >&2
      exit 1
    }
    /bin/sleep 1
  done
fi

echo "operation_id=$operation_id"
bindings_args=
if [ "$action" = "initialize" ]; then
  bindings_args=$initial_bindings
fi
if [ "$action" = "initialize" ]; then
  "$operator" \
    --action "$action" \
    --request-file "$request" \
    --bindings-file "$bindings_args" \
    --operator-approval "$approval" || {
      echo "Main initialization did not complete; retry only with the same operation ID." >&2
      exit 1
    }
elif ! "$operator" \
  --action "$action" \
  --request-file "$request" \
  --operator-approval "$approval"
then
  echo "Main control did not complete; Router restart will be attempted." >&2
  exit 1
fi

/bin/launchctl bootstrap "$domain" "$plist"
router_stopped=false

deadline=$(( $(/bin/date '+%s') + 90 ))
while ! status_is_quiescent; do
  [ "$(/bin/date '+%s')" -lt "$deadline" ] || {
    echo "Main control completed, but Router readiness was not restored." >&2
    exit 1
  }
  /bin/sleep 1
done

trap - EXIT HUP INT TERM
echo "owner_main_control=complete"
echo "persona=$persona"
echo "action=$action"
echo "operation_id=$operation_id"
echo "router_ready=true"
