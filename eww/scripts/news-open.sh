#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
id="${1:-}"
[ -n "$id" ] || exit 0
python3 "$HOME/.config/eww/scripts/news-article.py" "$id" >/dev/null 2>&1 || exit 0
height=$(jq -r '.height // 360' "$HOME/.cache/eww-news-selected.json" 2>/dev/null)
case "$height" in ''|*[!0-9]*) height=360 ;; esac
y="${2:-0}"
case "$y" in ''|*[!0-9]*) y=0 ;; esac
screen_height=$(niri msg --json outputs 2>/dev/null | jq -r 'if type == "array" then (map(.logical.height) | max) else (.[].logical.height | max) end' 2>/dev/null)
case "$screen_height" in ''|*[!0-9]*) screen_height="" ;; esac
if [ -n "$screen_height" ] && [ $((y + height)) -gt "$screen_height" ]; then
  y=$((screen_height - height))
fi
[ "$y" -lt 0 ] && y=0
eww --config "$HOME/.config/eww" close news_preview >/dev/null 2>&1 || true
sleep 0.2
eww --config "$HOME/.config/eww" open news_preview --pos "2544x${y}" --size "500x${height}" >/dev/null 2>&1 || true
