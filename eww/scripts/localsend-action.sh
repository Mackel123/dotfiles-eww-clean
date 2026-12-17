#!/bin/bash
# LocalSend: focus/open the GUI and reveal received files.
focus_app() {
  id=$(niri msg -j windows 2>/dev/null | jq -r '.[] | select(.app_id == "org.localsend.localsend_app") | .id' | head -1)
  if [ -n "$id" ]; then
    niri msg action focus-window --id "$id" >/dev/null 2>&1
  else
    setsid -f /usr/bin/localsend >/dev/null 2>&1
  fi
}
case "${1:-}" in
  open|send) focus_app ;;
  open-id)
    id="$2"
    path=$(python3 - "$id" <<'PY'
import json, sys
from pathlib import Path
p = Path.home() / ".local/share/org.localsend.localsend_app/shared_preferences.json"
try:
    data = json.loads(p.read_text())
except Exception:
    raise SystemExit(0)
for e in data.get("flutter.ls_receive_history") or []:
    try:
        it = json.loads(e)
    except Exception:
        continue
    if it.get("id") == sys.argv[1]:
        print(it.get("path") or "")
        break
PY
)
    [ -n "$path" ] || exit 0
    dir=$(dirname "$path"); [ -d "$dir" ] || dir="$HOME/Downloads"
    setsid -f xdg-open "$dir" >/dev/null 2>&1
    ;;
  open-dir) setsid -f xdg-open "$HOME/Downloads" >/dev/null 2>&1 ;;
esac
