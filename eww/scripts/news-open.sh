#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
id="${1:-}"
[ -n "$id" ] || exit 0

selected="$HOME/.cache/eww-news-selected.json"
cache="$HOME/.cache/eww-news.json"
base_y="${2:-0}"
case "$base_y" in ''|*[!0-9]*) base_y=0 ;; esac

base_item=$(jq -c --arg id "$id" '.items[]? | select(.id == $id)' "$cache" 2>/dev/null)
[ -n "$base_item" ] || exit 0
printf '%s\n' "$base_item" | jq '. + {content:(.summary // ""), content_is_fallback:false, height:360}' > "$selected"

screen_height=$(niri msg --json outputs 2>/dev/null | jq -r 'if type == "array" then (map(.logical.height) | max) else (.[].logical.height | max) end' 2>/dev/null)
case "$screen_height" in ''|*[!0-9]*) screen_height="" ;; esac

open_preview() {
  local height="$1" y="$base_y"
  local value
  value=$(jq -r '.height // 360' "$selected" 2>/dev/null)
  case "$value" in ''|*[!0-9]*) value=360 ;; esac
  height="$value"
  if [ -n "$screen_height" ] && [ $((y + height)) -gt "$screen_height" ]; then
    y=$((screen_height - height))
  fi
  [ "$y" -lt 0 ] && y=0
  eww --config "$HOME/.config/eww" close news_preview >/dev/null 2>&1 || true
  sleep 0.2
  eww --config "$HOME/.config/eww" open news_preview --pos "2544x${y}" --size "500x${height}" >/dev/null 2>&1 ||
    eww --config "$HOME/.config/eww" open news_preview --size "500x${height}" >/dev/null 2>&1 || true
}

# Show something immediately; full-text extraction can be slow on some sites.
open_preview 360
if python3 "$HOME/.config/eww/scripts/news-article.py" "$id" >/dev/null 2>&1; then
  open_preview "$(jq -r '.height // 360' "$selected" 2>/dev/null)"
fi
