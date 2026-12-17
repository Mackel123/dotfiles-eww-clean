#!/bin/bash
# Notification search/filter state shared by the Eww poll and filter controls.
STATE="$HOME/.cache/eww-notif-filter.json"
LOCK="$STATE.lock"
mkdir -p "$HOME/.cache"
[ -f "$STATE" ] || echo '{"search":"","filter":"all"}' > "$STATE"
jq -e 'type == "object"' "$STATE" >/dev/null 2>&1 || echo '{"search":"","filter":"all"}' > "$STATE"
exec 9>"$LOCK"
flock -x 9
case "${1:-read}" in
  read)
    cat "$STATE"
    ;;
  search)
    shift
    query="$*"
    jq --arg q "$query" '.search = $q' "$STATE" > "$STATE.tmp" && mv -f "$STATE.tmp" "$STATE"
    ;;
  filter)
    value="${2:-all}"
    case "$value" in all|urgent|shots) ;; *) value="all" ;; esac
    jq --arg f "$value" '.filter = $f' "$STATE" > "$STATE.tmp" && mv -f "$STATE.tmp" "$STATE"
    ;;
  reset)
    echo '{"search":"","filter":"all"}' > "$STATE"
    ;;
esac
