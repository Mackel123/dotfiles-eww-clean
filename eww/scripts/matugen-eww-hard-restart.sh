#!/usr/bin/env bash
# Matugen post_hook: fully stop all Eww processes (including stale/duplicate
# daemons and stuck CLI clients) and rebuild the desktop windows.
set -uo pipefail
export PATH="$HOME/.local/bin:$PATH"
CONFIG="$HOME/.config/eww"
LOCK="/tmp/eww-matugen-hard-restart.lock"
exec 9>"$LOCK"
flock -n 9 || exit 0

page=$(eww --no-daemonize --config "$CONFIG" get current-page 2>/dev/null || true)
expanded=$(eww --no-daemonize --config "$CONFIG" get expanded 2>/dev/null || true)
mapfile -t wins < <(eww --no-daemonize --config "$CONFIG" active-windows 2>/dev/null | cut -d: -f1)

# start_desktop kills every Eww process (daemon and clients), the stale
# playerctl watchers, cava helpers and bg_menu, then starts one clean set.
"$HOME/.config/niri/scripts/start_desktop.sh" >/dev/null 2>&1 || true
for _ in $(seq 1 60); do
  compgen -G "/run/user/$(id -u)/eww-server*" >/dev/null && break
  sleep 0.1
done
sleep 0.4

mapfile -t open_now < <(eww --no-daemonize --config "$CONFIG" active-windows 2>/dev/null | cut -d: -f1)
to_open=()
for w in "${wins[@]}"; do
  [ -n "$w" ] || continue
  if ! printf '%s\n' "${open_now[@]}" | grep -qxF "$w"; then
    to_open+=("$w")
  fi
done
if [ "${#to_open[@]}" -gt 0 ]; then
  eww --no-daemonize --config "$CONFIG" open-many "${to_open[@]}" >/dev/null 2>&1 || true
fi
[ -n "$page" ] && eww --no-daemonize --config "$CONFIG" update current-page="$page" >/dev/null 2>&1 || true
[ -n "$expanded" ] && eww --no-daemonize --config "$CONFIG" update expanded="$expanded" >/dev/null 2>&1 || true

~/.config/eww/scripts/panel-notification-mode.sh >/dev/null 2>&1 || true
