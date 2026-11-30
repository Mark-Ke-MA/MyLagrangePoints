#!/bin/sh
set -eu

if [ "$#" -ne 2 ] || [ "$1" != "--persona" ]; then
  echo "usage: content-free-status.sh --persona <name>" >&2
  exit 2
fi
persona=$2
case "$persona" in
  ""|*[!A-Za-z0-9_-]*) echo "invalid persona" >&2; exit 2 ;;
esac

router_root="/Users/owner/.codex-router"
state_dir="$router_root/state/personas/$persona"
database="$state_dir/router.sqlite3"
health_socket="$state_dir/health.sock"
router_plist="/Users/owner/Library/LaunchAgents/com.owner.codex.router.$persona.plist"
appserver_label="com.owner.codex.appserver.$persona"
router_label="com.owner.codex.router.$persona"
uid=$(/usr/bin/id -u)

service_state() {
  label=$1
  if /bin/launchctl print "gui/$uid/$label" >/dev/null 2>&1; then
    echo true
  else
    echo false
  fi
}

echo "appserver_loaded=$(service_state "$appserver_label")"
echo "router_loaded=$(service_state "$router_label")"

/usr/bin/python3 - "$router_plist" "$database" "$health_socket" <<'PY'
import json
import os
import plistlib
import socket
import sqlite3
import sys

plist_path, database, health_socket = sys.argv[1:]

release = "unavailable"
try:
    with open(plist_path, "rb") as handle:
        args = plistlib.load(handle).get("ProgramArguments", [])
    for value in args:
        marker = "/.codex-router/releases/"
        if marker in value:
            parts = value.split("/")
            index = parts.index("releases")
            if len(parts) > index + 2:
                release = parts[index + 2]
                break
except Exception:
    pass
print("router_release=" + release)

ready = False
try:
    client = socket.socket(socket.AF_UNIX)
    client.settimeout(3)
    client.connect(health_socket)
    client.sendall(b"readyz\n")
    ready = json.loads(client.recv(4096)).get("ready") is True
    client.close()
except Exception:
    pass
print("router_ready=" + ("true" if ready else "false"))

if not os.path.isfile(database):
    print("database_present=false")
    raise SystemExit(0)

print("database_present=true")
connection = sqlite3.connect("file:" + database + "?mode=ro", uri=True)
print("sqlite_quick_check=" + connection.execute("pragma quick_check").fetchone()[0])
schema_version = connection.execute("pragma user_version").fetchone()[0]
print("schema_version=" + str(schema_version))
if schema_version == 0:
    tables = connection.execute(
        "select count(*) from sqlite_master "
        "where type='table' and name not like 'sqlite_%'"
    ).fetchone()[0]
    print("unversioned_table_count=" + str(tables))
    print("main_present=false")
    raise SystemExit(0)
print(
    "nonterminal_jobs="
    + str(
        connection.execute(
            "select count(*) from turn_jobs "
            "where state not in ('delivered','dead_letter')"
        ).fetchone()[0]
    )
)
print(
    "undelivered_outbox="
    + str(
        connection.execute(
            "select count(*) from outbox where state!='delivered'"
        ).fetchone()[0]
    )
)
print(
    "activity_rows="
    + str(connection.execute("select count(*) from activity_indicators").fetchone()[0])
)
main = connection.execute(
    "select generation from thread_aliases "
    "where alias='main' and protected=1 and status='active'"
).fetchone()
print("main_present=" + ("true" if main else "false"))
if main:
    print("main_generation=" + str(main[0]))
PY
