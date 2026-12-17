#!/bin/bash
# Toggle whether notifications from one app in one time group are expanded.
key="${1:-}"
[ -z "$key" ] && exit 0
EXPANDED="$HOME/.cache/eww-notif-expanded.json"
mkdir -p "$HOME/.cache"
[ -f "$EXPANDED" ] || echo '{}' > "$EXPANDED"
jq -e 'type == "object"' "$EXPANDED" >/dev/null 2>&1 || echo '{}' > "$EXPANDED"
jq --arg key "$key" 'if has($key) then del(.[$key]) else .[$key] = true end' \
  "$EXPANDED" > "$EXPANDED.tmp" && mv -f "$EXPANDED.tmp" "$EXPANDED"
