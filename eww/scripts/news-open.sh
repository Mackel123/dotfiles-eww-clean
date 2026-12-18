#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
id="${1:-}"
[ -n "$id" ] || exit 0
python3 "$HOME/.config/eww/scripts/news-article.py" "$id" >/dev/null 2>&1 || exit 0
height=$(jq -r '.height // 360' "$HOME/.cache/eww-news-selected.json" 2>/dev/null)
case "$height" in ''|*[!0-9]*) height=360 ;; esac
eww --config "$HOME/.config/eww" close news_preview >/dev/null 2>&1 || true
sleep 0.2
eww --config "$HOME/.config/eww" open news_preview --size "500x${height}" >/dev/null 2>&1 || true
