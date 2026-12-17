#!/usr/bin/env bash
# Single-flight, idempotent control for the Eww panel.
# Guarantees that panel open/close/toggle cannot leave two Eww daemons or two
# panel surfaces running.
set -u
export PATH="$HOME/.local/bin:$PATH"
CONFIG="$HOME/.config/eww"
RUNTIME="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
LOCK="$RUNTIME/eww-panel-control.lock"
EWW=(eww --no-daemonize --config "$CONFIG")
action="${1:-status}"

daemon_count() {
  ss -xlpH 2>/dev/null \
    | grep -F "$RUNTIME/eww-server" \
    | grep -o 'pid=[0-9]*' \
    | cut -d= -f2 | sort -u | wc -l | tr -d ' '
}

healthy() { timeout 1 "${EWW[@]}" ping >/dev/null 2>&1; }

panel_open_eww() {
  timeout 1 "${EWW[@]}" active-windows 2>/dev/null | grep -q '^panel:'
}

niri_socket() {
  if [ -n "${NIRI_SOCKET:-}" ] && [ -S "$NIRI_SOCKET" ]; then
    printf '%s\n' "$NIRI_SOCKET"
    return 0
  fi
  local s
  s=$(ls "$RUNTIME"/niri.wayland-*.sock 2>/dev/null | head -n1)
  [ -n "$s" ] && printf '%s\n' "$s"
}

panel_layers() {
  command -v niri >/dev/null 2>&1 || return 1
  command -v jq >/dev/null 2>&1 || return 1
  local s n
  s=$(niri_socket) || return 1
  [ -n "$s" ] || return 1
  n=$(NIRI_SOCKET="$s" timeout 2 niri msg --json layers 2>/dev/null \
      | jq '[.[] | select(.namespace == "eww-panel")] | length' 2>/dev/null) || return 1
  case "$n" in ''|*[!0-9]*) return 1 ;; esac
  printf '%s\n' "$n"
}

# The compositor is authoritative for what is actually visible. If Niri is
# unavailable, fall back to Eww's own window list.
panel_visible() {
  local n l
  if l=$(panel_layers); then
    [ "$l" -gt 0 ]
    return
  fi
  n=$(daemon_count)
  if [ "$n" -eq 1 ] && healthy; then
    panel_open_eww
    return
  fi
  return 1
}

wait_panel_ready() {
  local i n l
  for i in $(seq 1 30); do
    n=$(daemon_count)
    if l=$(panel_layers); then
      if [ "$l" -eq 1 ] && [ "$n" -eq 1 ] && healthy; then
        return 0
      fi
    elif [ "$n" -eq 1 ] && healthy && panel_open_eww; then
      return 0
    fi
    sleep 0.1
  done
  return 1
}

wait_panel_closed() {
  local i
  for i in $(seq 1 30); do
    if ! panel_visible; then
      return 0
    fi
    sleep 0.1
  done
  return 1
}

# Stop every Eww process and rebuild exactly one daemon. The start script opens
# the resident windows but not the panel. Close fd 9 so the new daemon cannot
# inherit the panel-control lock.
clean_restart() {
  "$HOME/.config/niri/scripts/start_desktop.sh" 9>&- >/dev/null 2>&1 || true
  local i
  for i in $(seq 1 100); do
    if [ "$(daemon_count)" -eq 1 ] && healthy; then
      return 0
    fi
    sleep 0.1
  done
  return 1
}

open_panel() {
  local n l page=""
  n=$(daemon_count)
  l=$(panel_layers || true)

  # Idempotent: one healthy daemon and one visible panel is a no-op.
  if [ "$n" -eq 1 ] && healthy; then
    if [ -n "$l" ]; then
      [ "$l" -eq 1 ] && return 0
    elif panel_open_eww; then
      return 0
    fi
  fi

  page=$(timeout 2 "${EWW[@]}" get current-page 2>/dev/null || true)

  # No daemon, multiple daemons, an unresponsive daemon, or duplicated panel
  # surfaces: heal first.
  if [ "$n" -ne 1 ] || ! healthy || { [ -n "$l" ] && [ "$l" -gt 1 ]; }; then
    clean_restart || return 1
  fi

  timeout 2 "${EWW[@]}" update expanded="" >/dev/null 2>&1 || true
  timeout 2 "${EWW[@]}" open panel >/dev/null 2>&1 || true

  if ! wait_panel_ready; then
    # One clean retry only; never fall back to auto-starting a daemon.
    clean_restart || return 1
    timeout 2 "${EWW[@]}" update expanded="" >/dev/null 2>&1 || true
    timeout 2 "${EWW[@]}" open panel >/dev/null 2>&1 || true
    wait_panel_ready || return 1
  fi

  [ -n "$page" ] && timeout 2 "${EWW[@]}" update current-page="$page" >/dev/null 2>&1 || true
  ~/.config/eww/scripts/ai-chat-panel-open.sh
  ~/.config/eww/scripts/panel-notification-mode.sh open
  return 0
}

close_panel() {
  local n l
  n=$(daemon_count)
  l=$(panel_layers || true)
  if [ "$n" -eq 0 ]; then
    return 0
  fi

  if [ "$n" -eq 1 ] && healthy; then
    if { [ -n "$l" ] && [ "$l" -gt 0 ]; } || panel_open_eww; then
      ~/.config/eww/scripts/ai-chat-panel-close.sh
      timeout 2 "${EWW[@]}" close panel >/dev/null 2>&1 || true
      if ! wait_panel_closed; then
        timeout 2 "${EWW[@]}" close panel >/dev/null 2>&1 || true
        if ! wait_panel_closed; then
          clean_restart || return 1
        fi
      fi
      ~/.config/eww/scripts/panel-notification-mode.sh close
    fi
    return 0
  fi

  # Duplicate/unhealthy daemons: a clean rebuild removes all panel surfaces.
  ~/.config/eww/scripts/ai-chat-panel-close.sh
  clean_restart || return 1
}

case "$action" in
  status)
    if panel_visible; then
      printf '%s\n' '{"text":"󰂛","tooltip":"Eww panel: open (click to close)","class":"open"}'
    else
      printf '%s\n' '{"text":"󰂜","tooltip":"Eww panel: closed (click to open)","class":"closed"}'
    fi
    ;;
  open|close|toggle)
    exec 9>"$LOCK"
    if ! flock -w 15 9; then
      exit 1
    fi
    case "$action" in
      open)   open_panel ;;
      close)  close_panel ;;
      toggle)
        if panel_visible; then close_panel; else open_panel; fi
        ;;
    esac
    ;;
  *)
    printf 'usage: %s {open|close|toggle|status}\n' "$0" >&2
    exit 2
    ;;
esac
