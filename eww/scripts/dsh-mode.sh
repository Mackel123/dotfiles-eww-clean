#!/bin/bash
state="$HOME/.cache/eww-dsh-mode"
mode=$(cat "$state" 2>/dev/null)
case "$mode" in standard|cordis) ;; *) mode="standard" ;; esac
case "${1:-current}" in
  current) jq -cn --arg m "$mode" '{mode:$m}' ;;
  toggle)
    if [ "$mode" = standard ]; then mode=cordis; else mode=standard; fi
    mkdir -p "$(dirname "$state")"
    printf '%s' "$mode" > "$state"
    jq -cn --arg m "$mode" '{mode:$m}'
    ;;
  set)
    case "${2:-}" in standard|cordis) mode="$2" ;; *) exit 2 ;; esac
    mkdir -p "$(dirname "$state")"
    printf '%s' "$mode" > "$state"
    jq -cn --arg m "$mode" '{mode:$m}'
    ;;
esac
