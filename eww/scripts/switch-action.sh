#!/bin/bash
# Common control-center toggles (replaces the unused Bluetooth row).
case "${1:-}" in
  mic) wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle ;;
  sink) wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle ;;
  power)
    if [ "$(powerprofilesctl get 2>/dev/null)" = "power-saver" ]; then
      powerprofilesctl set balanced
    else
      powerprofilesctl set power-saver
    fi
    ;;
  awake)
    if pgrep -f '^systemd-inhibit --what=idle:sleep --who=eww' >/dev/null 2>&1; then
      pkill -f '^systemd-inhibit --what=idle:sleep --who=eww' 2>/dev/null || true
    else
      nohup systemd-inhibit --what=idle:sleep --who=eww --why='Stay awake' --mode=block sleep infinity >/dev/null 2>&1 &
    fi
    ;;
esac
