#!/bin/bash
# Recent LocalSend receive records, newest first, for the control-center menu.
python3 - <<'PY'
import json
from pathlib import Path
from datetime import datetime
p = Path.home() / ".local/share/org.localsend.localsend_app/shared_preferences.json"
try:
    data = json.loads(p.read_text())
except Exception:
    print('{"items":[]}')
    raise SystemExit(0)
raw = data.get("flutter.ls_receive_history") or []
items = []
for e in raw:
    try:
        it = json.loads(e)
    except Exception:
        continue
    if it.get("isMessage"):
        continue
    path = it.get("path") or ""
    ft = (it.get("fileType") or "").lower()
    icon = {"image": "󰋩", "video": "󰕧", "audio": "󰎈", "text": "󰈙"}.get(ft, "󰈔")
    items.append({
        "id": it.get("id", ""),
        "name": it.get("fileName") or Path(path).name or "File",
        "path": path,
        "sender": it.get("senderAlias") or Unknown device,
        "timestamp": it.get("timestamp") or "",
        "icon": icon,
    })
items.sort(key=lambda x: x.get("timestamp") or "", reverse=True)
print(json.dumps({"items": items[:8]}, ensure_ascii=False))
PY
