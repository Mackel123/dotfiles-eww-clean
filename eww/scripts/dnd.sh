#!/bin/bash
# DND controls: manual on/off, timed DND and a recurring night schedule.
set -u
export PATH="$HOME/.local/bin:$PATH"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}"

STATE="$HOME/.cache/eww-dnd-timer.json"
SCRIPT="$HOME/.config/eww/scripts/dnd.sh"

dnd_is_on() { makoctl mode 2>/dev/null | grep -qx 'do-not-disturb'; }
dnd_on() { makoctl mode -a do-not-disturb >/dev/null 2>&1 || true; }
dnd_off() { makoctl mode -r do-not-disturb >/dev/null 2>&1 || true; }

stop_timed() {
  local unit=""
  if [ -f "$STATE" ]; then
    unit=$(jq -r '.unit // empty' "$STATE" 2>/dev/null)
  fi
  if [ -n "$unit" ]; then
    systemctl --user stop "$unit.timer" "$unit.service" >/dev/null 2>&1 || true
  fi
  rm -f "$STATE"
}

start_timed() {
  local minutes="$1" seconds until unit
  seconds=$(awk -v m="$minutes" 'BEGIN { printf "%.0f", m * 60 }')
  [ "$seconds" -gt 0 ] || { echo "invalid duration" >&2; exit 2; }
  until=$(( $(date +%s) + seconds ))
  unit="eww-dnd-timed-$(date +%s)-$$"
  stop_timed
  mkdir -p "$HOME/.cache"
  printf '{"until":%s,"unit":"%s"}\n' "$until" "$unit" > "$STATE"
  if ! systemd-run --user --unit="$unit" --collect \
      --on-active="${seconds}s" --timer-property=AccuracySec=1s \
      --service-type=oneshot --no-block \
      "$SCRIPT" expire "$until" >/dev/null 2>&1; then
    rm -f "$STATE"
    echo "failed to start DND timer" >&2
    exit 1
  fi
  dnd_on
}

night_is_on() {
  [ "$(systemctl --user is-enabled eww-dnd-night-on.timer 2>/dev/null | head -1)" = "enabled" ]
}

night_on() {
  systemctl --user enable --now eww-dnd-night-off.timer eww-dnd-night-on.timer >/dev/null 2>&1
}
night_off() {
  systemctl --user disable --now eww-dnd-night-off.timer eww-dnd-night-on.timer >/dev/null 2>&1 || true
}

case "${1:-}" in
  on) dnd_on ;;
  off) stop_timed; dnd_off ;;
  toggle) if dnd_is_on; then stop_timed; dnd_off; else dnd_on; fi ;;
  timer)
    minutes="${2:-}"
    [[ "$minutes" =~ ^[0-9]+([.][0-9]+)?$ ]] || exit 2
    start_timed "$minutes"
    ;;
  cancel) stop_timed; dnd_off ;;
  expire)
    until="${2:-}"
    saved=""
    [ -f "$STATE" ] && saved=$(jq -r '.until // empty' "$STATE" 2>/dev/null)
    if [ -n "$saved" ] && [ "$saved" = "$until" ]; then
      rm -f "$STATE"
      dnd_off
    fi
    ;;
  night)
    case "${2:-toggle}" in
      on) night_on ;;
      off) night_off ;;
      toggle) if night_is_on; then night_off; else night_on; fi ;;
      status) night_is_on && echo on || echo off ;;
      *) exit 2 ;;
    esac
    ;;
  night-on) dnd_on ;;
  night-off) dnd_off ;;
  status)
    if dnd_is_on; then echo on; else echo off; fi
    ;;
  *) echo "usage: $0 on|off|toggle|timer <minutes>|cancel|night on|off|toggle|status" >&2; exit 2 ;;
esac
