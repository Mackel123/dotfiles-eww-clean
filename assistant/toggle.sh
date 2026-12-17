#!/bin/bash
# Toggle the standalone Assistant window.
set -u
ASSISTANT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/assistant"
PIDFILE="$HOME/.cache/assistant.pid"
LOG="$HOME/.cache/assistant.log"

if [ -f "$PIDFILE" ]; then
  pid=$(cat "$PIDFILE" 2>/dev/null || true)
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    rm -f "$PIDFILE"
    exit 0
  fi
  rm -f "$PIDFILE"
fi

# A process may still exist after a stale/missing pidfile.
if pgrep -f "^python3 ${ASSISTANT_DIR}/assistant.py$" >/dev/null 2>&1; then
  pkill -f "^python3 ${ASSISTANT_DIR}/assistant.py$" 2>/dev/null || true
  exit 0
fi

lib=$(ldconfig -p 2>/dev/null | awk '/libgtk4-layer-shell\.so/{print $NF; exit}')
[ -z "$lib" ] && lib=/usr/lib/libgtk4-layer-shell.so.0
mkdir -p "$HOME/.cache"
setsid -f env LD_PRELOAD="$lib" python3 "${ASSISTANT_DIR}/assistant.py" >>"$LOG" 2>&1
