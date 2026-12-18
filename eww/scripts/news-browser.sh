#!/bin/bash
url=$(jq -r '.full_url // .url // ""' "$HOME/.cache/eww-news-selected.json" 2>/dev/null)
[ -n "$url" ] || exit 0
nohup xdg-open "$url" >/dev/null 2>&1 &
