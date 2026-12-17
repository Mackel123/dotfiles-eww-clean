#!/bin/bash
# Persist and apply the Matugen mode for the current wallpaper.
mode="${1:-}"
case "$mode" in light|dark|smart) ;; *) echo "usage: $0 light|dark|smart" >&2; exit 2 ;; esac
mkdir -p "$HOME/.cache"
printf '%s' "$mode" > "$HOME/.cache/eww-matugen-mode"
wallpaper="$HOME/.cache/wallpaper/current_wallpaper"
[ -f "$wallpaper" ] || exit 0
exec matugen image "$wallpaper" --source-color-index 1 --mode "$mode"
