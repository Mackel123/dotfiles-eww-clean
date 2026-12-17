#!/bin/bash
# Restart Fcitx5 inside the Niri/desktop session. Matugen's post_hook can
# inherit an X11-only environment from Eww, which makes Fcitx5 fall back to
# the default light classic UI instead of the Matugen theme.
uid="$(id -u)"
runtime="${XDG_RUNTIME_DIR:-/run/user/$uid}"
export XDG_RUNTIME_DIR="$runtime"
export XDG_CURRENT_DESKTOP="${XDG_CURRENT_DESKTOP:-niri}"
export XDG_SESSION_TYPE=wayland

niri_socket="$(ls "$runtime"/niri.*.sock 2>/dev/null | head -1 || true)"
if [ -n "$niri_socket" ] && command -v niri >/dev/null 2>&1; then
  NIRI_SOCKET="$niri_socket" niri msg action spawn -- bash -lc 'exec /usr/bin/fcitx5 -r' >/dev/null 2>&1
  exit 0
fi

# Fallback when the Niri socket is not available.
if [ -z "${WAYLAND_DISPLAY:-}" ]; then
  for socket in "$runtime"/wayland-*; do
    [ -S "$socket" ] || continue
    WAYLAND_DISPLAY="${socket##*/}"
    break
  done
fi
export WAYLAND_DISPLAY DISPLAY="${DISPLAY:-:1}" XMODIFIERS="${XMODIFIERS:-@im=fcitx}" GTK_IM_MODULE=fcitx
nohup /usr/bin/fcitx5 -r >/dev/null 2>&1 &
