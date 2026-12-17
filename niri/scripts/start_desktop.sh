#!/usr/bin/env bash
export PATH="$HOME/.local/bin:$PATH"
EWW_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/eww"

# 1. Close the panel first only when a daemon socket already exists. A plain
# `eww close` with no daemon auto-starts one and races with the startup below.
if compgen -G "/run/user/$(id -u)/eww-server*" >/dev/null; then
  timeout 2 eww --no-daemonize close panel >/dev/null 2>&1 || true
fi
# Gracefully terminate every eww process and helper so windows/layers are never
# duplicated.
for p in $(pgrep -x eww); do
  kill -TERM "$p" 2>/dev/null
done
pkill -f "^python3 ${EWW_DIR}/scripts/bg_menu.py$" 2>/dev/null
sleep 0.4
for p in $(pgrep -x eww); do
  kill -KILL "$p" 2>/dev/null
done
pkill -9 -f "^python3 ${EWW_DIR}/scripts/bg_menu.py$" 2>/dev/null
pkill -f '^sh -c playerctl --follow' 2>/dev/null
pkill -f '^playerctl --follow' 2>/dev/null
pkill -f 'cava_wave.py' 2>/dev/null
rm -f /run/user/$(id -u)/eww-server*

# 2. 启动常驻底层背景捕获与右键菜单服务
"${EWW_DIR}/scripts/bg_menu.py" &

# 3. 等待底层 Layer-Shell 就绪后启动 Eww 守护进程
sleep 0.6
eww daemon &

# 4. Wait for the socket instead of a fixed sleep. Calling the Eww CLI before
# the explicit daemon is ready makes Eww 0.6 auto-start a second daemon, which
# races the window opens and leaves only some windows alive.
for _ in $(seq 1 50); do
  compgen -G "/run/user/$(id -u)/eww-server*" >/dev/null && break
  sleep 0.1
done
sleep 0.4

# 5. Open the resident windows in one IPC call (one daemon request instead of
# five near-simultaneous requests).
eww --no-daemonize open-many editorial_cal_win editorial_dash_win gamepad_widget desktop_icons watcher >/dev/null 2>&1 || true

~/.config/eww/scripts/panel-notification-mode.sh >/dev/null 2>&1 || true
