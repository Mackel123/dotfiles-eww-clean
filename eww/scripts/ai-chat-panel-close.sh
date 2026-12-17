#!/bin/bash
# Close lifecycle for the Eww panel AI chat: stop local panel-AI workers,
# then cancel the panel AI's DSH turn (not the DSH Web conversation).
export PATH="$HOME/.local/bin:$PATH"
DIR="$(cd "$(dirname "$0")" && pwd)"

# Stop panel-AI worker processes first.
for p in $(pgrep -f 'ai-chat-worker\.sh' 2>/dev/null); do
  kill -TERM "$p" 2>/dev/null || true
done

# Stop only bridge clients using the panel AI shared state (default state),
# never the separate assistant state file.
python3 - <<'PY'
from pathlib import Path
import os, signal
default = str(Path.home()/'.cache/eww-dsh-chat.json')
for proc in Path('/proc').iterdir():
    if not proc.name.isdigit():
        continue
    try:
        cmd = (proc/'cmdline').read_bytes()
        if b'dsh_bridge.py' not in cmd or b' send' not in cmd:
            continue
        env = (proc/'environ').read_bytes().split(b'\0')
        state = next((e.split(b'=',1)[1].decode() for e in env if e.startswith(b'EWW_DSH_STATE=')), default)
        if state == default:
            os.kill(int(proc.name), signal.SIGTERM)
    except Exception:
        pass
PY

# Cancel the currently running panel-AI DSH turn; this stops long tool calls.
timeout 5s python3 "$DIR/dsh_bridge.py" cancel >/dev/null 2>&1 || true
