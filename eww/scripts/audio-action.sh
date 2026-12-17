#!/bin/bash
# PipeWire audio actions for the Eww control center.
case "${1:-}" in
  default)
    id="${2:-}"
    [[ "$id" =~ ^[0-9]+$ ]] || exit 1
    wpctl set-default "$id"
    ;;
  volume)
    value="${2:-}"
    [[ "$value" =~ ^[0-9]+([.][0-9]+)?$ ]] || exit 1
    value=$(awk -v v="$value" 'BEGIN { if (v < 0) v=0; if (v > 100) v=100; printf "%.0f", v }')
    wpctl set-volume @DEFAULT_AUDIO_SINK@ "${value}%"
    ;;
  mute)
    wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle
    ;;
  stream-volume)
    id="${2:-}"; value="${3:-}"
    [[ "$id" =~ ^[0-9]+$ ]] || exit 1
    [[ "$value" =~ ^[0-9]+([.][0-9]+)?$ ]] || exit 1
    value=$(awk -v v="$value" 'BEGIN { if (v < 0) v=0; if (v > 100) v=100; printf "%.0f", v }')
    wpctl set-volume "$id" "${value}%"
    ;;
  stream-mute)
    id="${2:-}"
    [[ "$id" =~ ^[0-9]+$ ]] || exit 1
    wpctl set-mute "$id" toggle
    ;;
esac
