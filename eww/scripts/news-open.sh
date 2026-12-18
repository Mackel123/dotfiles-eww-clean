#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
id="${1:-}"
[ -n "$id" ] || exit 0
cache="$HOME/.cache/eww-news.json"
[ -s "$cache" ] || exit 0
item=$(jq -c --arg id "$id" '[.items[]? | select(.id == $id)][0] // empty' "$cache" 2>/dev/null)
[ -n "$item" ] || exit 0
out="$HOME/.cache/eww-news-selected.json"
tmp="$HOME/.cache/.eww-news-selected.$$"
printf '%s\n' "$item" > "$tmp" && mv -f "$tmp" "$out"
eww --config "$HOME/.config/eww" open news_preview >/dev/null 2>&1 || true
