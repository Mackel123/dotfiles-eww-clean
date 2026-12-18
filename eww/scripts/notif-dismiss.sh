#!/bin/bash
id="${1:-}"
[ -z "$id" ] && exit 0
printf '%s dismiss-start id=%s\n' "$(date +%T)" "$id" >>/tmp/notif-dismiss.log
DISMISSED="$HOME/.cache/eww-notif-dismissed.json"
mkdir -p "$HOME/.cache"
[ -f "$DISMISSED" ] || echo '{}' > "$DISMISSED"
jq -e 'type == "object"' "$DISMISSED" >/dev/null 2>&1 || echo '{}' > "$DISMISSED"

# Remember the dismissal so history entries disappear from the Eww panel too.
jq --arg id "$id" --argjson now "$(date +%s)" '.[$id] = $now' \
  "$DISMISSED" > "$DISMISSED.tmp" && mv "$DISMISSED.tmp" "$DISMISSED"

# If it is still a live popup, also dismiss it in mako.
if makoctl list -j 2>/dev/null | jq -e --arg id "$id" \
  'any(.[]?; (.id | tostring) == $id)' >/dev/null 2>&1; then
  makoctl dismiss -n "$id" >/dev/null 2>&1 || true
fi
printf '%s dismiss-done id=%s\n' "$(date +%T)" "$id" >>/tmp/notif-dismiss.log
