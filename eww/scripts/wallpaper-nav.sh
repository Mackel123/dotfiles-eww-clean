#!/bin/bash
dir="${1:-next}"
STATE="$HOME/.cache/eww-wallpaper-state.json"
mkdir -p "$HOME/.cache"
[ -f "$STATE" ] || echo '{"tab":"local","local":0,"wallhaven":0}' > "$STATE"

tab=$(jq -r '.tab // "local"' "$STATE" 2>/dev/null)
case "$tab" in local|wallhaven) ;; *) tab="local" ;; esac
cur=$(jq -r --arg t "$tab" '.[$t] // 0' "$STATE" 2>/dev/null)
case "$cur" in ''|*[!0-9]*) cur=0 ;; esac

count=$("$HOME/.config/eww/scripts/wallpaper.sh" count "$tab" 2>/dev/null)
case "$count" in ''|*[!0-9]*) count=0 ;; esac
if [ "$count" -eq 0 ]; then
  jq --arg t "$tab" '.[$t] = 0' "$STATE" > "$STATE.tmp" && mv "$STATE.tmp" "$STATE"
  exit 0
fi

case "$dir" in
  prev) new=$(( (cur - 1 + count) % count )) ;;
  next) new=$(( (cur + 1) % count )) ;;
  *) exit 1 ;;
esac

jq --arg t "$tab" --argjson n "$new" '.[$t] = $n' "$STATE" > "$STATE.tmp" && mv "$STATE.tmp" "$STATE"
