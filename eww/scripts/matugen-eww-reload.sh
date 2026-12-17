#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
# Reload Eww after Matugen writes a new colors.scss.
# Eww 0.5's reload can drop layer windows, so preserve open windows and the panel's
# current page, and ensure the standard desktop widgets are reopened.
CONFIG="$HOME/.config/eww"
page=$(eww --no-daemonize --config "$CONFIG" get current-page 2>/dev/null || true)
expanded=$(eww --no-daemonize --config "$CONFIG" get expanded 2>/dev/null || true)
mapfile -t wins < <(eww --no-daemonize --config "$CONFIG" active-windows 2>/dev/null | cut -d: -f1)

eww --no-daemonize --config "$CONFIG" reload >/dev/null 2>&1
sleep 0.8

mapfile -t open_now < <(eww --no-daemonize --config "$CONFIG" active-windows 2>/dev/null | cut -d: -f1)
defaults=(desktop_icons editorial_cal_win editorial_dash_win gamepad_widget watcher)
to_open=()
for w in "${wins[@]}" "${defaults[@]}"; do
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

# Do not restart the background click service here. Its menus reload their own
# colors.scss when opened; restarting it after Eww re-creates its Bottom layer
# after the desktop icons and puts the full-screen catcher above them.

~/.config/eww/scripts/panel-notification-mode.sh >/dev/null 2>&1 || true
