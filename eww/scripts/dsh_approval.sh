#!/bin/bash
DIR="$HOME/.cache/eww-dsh-approvals"
case "${1:-current}" in
  current)
    if [ -s "$DIR/current.json" ]; then cat "$DIR/current.json"; else echo '{"eventId":""}'; fi
    ;;
  answer)
    [ -s "$DIR/current.json" ] || exit 0
    value="${2:-}"
    case "$value" in allowed-once|rejected) ;; *) exit 2 ;; esac
    event=$(jq -r '.eventId // empty' "$DIR/current.json")
    [ -n "$event" ] || exit 0
    printf '%s' "$value" > "$DIR/answer-$event"
    ;;
  clear)
    rm -f "$DIR/current.json" "$DIR"/answer-* 2>/dev/null || true
    ;;
esac
