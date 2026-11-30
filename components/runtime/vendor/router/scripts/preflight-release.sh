#!/bin/sh
set -eu

if [ "$#" -ne 5 ]; then
  echo "release preflight rejected" >&2
  exit 2
fi
tool=$1
approval=$2
router_plist=$3
appserver_plist=$4
persona=$5
for path in "$tool" "$approval" "$router_plist" "$appserver_plist"; do
  case "$path" in /*) ;; *) echo "release preflight rejected" >&2; exit 2 ;; esac
done
test -x "$tool"
exec "$tool" \
  --action preflight \
  --approval "$approval" \
  --router-plist "$router_plist" \
  --appserver-plist "$appserver_plist" \
  --label-suffix "$persona"
