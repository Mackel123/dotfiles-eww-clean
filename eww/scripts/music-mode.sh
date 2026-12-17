#!/bin/bash
# Cycle MPRIS shuffle / loop modes for the music card buttons.
case "${1:-}" in
  shuffle)
    state=$(playerctl shuffle 2>/dev/null)
    if [ "$state" = "On" ]; then playerctl shuffle Off >/dev/null 2>&1
    else playerctl shuffle On >/dev/null 2>&1; fi
    ;;
  loop)
    state=$(playerctl loop 2>/dev/null)
    case "$state" in
      None) playerctl loop Playlist >/dev/null 2>&1 ;;
      Playlist) playerctl loop Track >/dev/null 2>&1 ;;
      *) playerctl loop None >/dev/null 2>&1 ;;
    esac
    ;;
esac
