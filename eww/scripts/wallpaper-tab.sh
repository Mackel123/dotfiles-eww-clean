#!/bin/bash
tab="${1:-local}"
case "$tab" in local|wallhaven) ;; *) tab="local" ;; esac
STATE="$HOME/.cache/eww-wallpaper-state.json"
mkdir -p "$HOME/.cache"
[ -f "$STATE" ] || echo '{"tab":"local","local":0,"wallhaven":0}' > "$STATE"
jq --arg t "$tab" '.tab = $t' "$STATE" > "$STATE.tmp" && mv "$STATE.tmp" "$STATE"
