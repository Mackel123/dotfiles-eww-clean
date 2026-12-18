#!/usr/bin/env python3
import os, json, base64, configparser, gi, sys
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gio

desktop_dir = os.path.expanduser("~/Desktop")
os.makedirs(desktop_dir, exist_ok=True)
icon_theme = Gtk.IconTheme.get_default()

COLUMN_COUNT = 4

# Optional: scan_desktop.py --column N returns only the Nth sprite column.
column = None
try:
    if "--column" in sys.argv:
        column = int(sys.argv[sys.argv.index("--column") + 1])
except Exception:
    column = None

sort_file = os.path.expanduser("~/.cache/eww_sort_mode")
sort_mode = "name"
if os.path.exists(sort_file):
    with open(sort_file, "r", encoding="utf-8") as f:
        sort_mode = f.read().strip() or "name"

def resolve_icon_for_file(full_path, is_dir=False, custom_icon_name=None):
    if custom_icon_name and os.path.isfile(custom_icon_name):
        return custom_icon_name
    candidates = []
    if custom_icon_name:
        candidates.append(custom_icon_name)
    elif is_dir:
        candidates.append("folder")
    else:
        content_type, _ = Gio.content_type_guess(full_path, None)
        gicon = Gio.content_type_get_icon(content_type)
        if hasattr(gicon, "get_names"):
            candidates.extend(gicon.get_names())
        candidates.append("text-x-generic")

    for name in candidates:
        info = icon_theme.lookup_icon(name, 64, 0)
        if info:
            return info.get_filename()
    return ""

raw_entries = []
for entry in os.listdir(desktop_dir):
    if entry.startswith("."):
        continue
    full_path = os.path.join(desktop_dir, entry)
    is_dir = os.path.isdir(full_path)
    st = os.stat(full_path)
    ext = os.path.splitext(entry)[1].lower()
    raw_entries.append({
        "entry": entry,
        "full_path": full_path,
        "is_dir": is_dir,
        "mtime": st.st_mtime,
        "size": st.st_size,
        "ext": ext,
    })

# 文件夹始终置顶，随后按选定维度排序
if sort_mode == "modified":
    raw_entries.sort(key=lambda x: (not x["is_dir"], -x["mtime"]))
elif sort_mode == "size":
    raw_entries.sort(key=lambda x: (not x["is_dir"], -x["size"]))
elif sort_mode == "type":
    raw_entries.sort(key=lambda x: (not x["is_dir"], x["ext"], x["entry"].lower()))
else:
    raw_entries.sort(key=lambda x: (not x["is_dir"], x["entry"].lower()))

items = []
for idx, info in enumerate(raw_entries):
    row = idx // COLUMN_COUNT
    col = idx % COLUMN_COUNT
    if column is not None and col != column:
        continue
    entry = info["entry"]
    full_path = info["full_path"]
    is_dir = info["is_dir"]
    title = entry

    if entry.endswith(".desktop") and not is_dir:
        cp = configparser.ConfigParser(interpolation=None)
        try:
            cp.read(full_path, encoding="utf-8")
            sec = cp["Desktop Entry"]
            title = sec.get("Name") or entry[:-8]
            icon_name = sec.get("Icon", "application-x-executable")
            icon_path = resolve_icon_for_file(full_path, False, icon_name)
        except Exception:
            icon_path = resolve_icon_for_file(full_path, False, "application-x-executable")
    else:
        icon_path = resolve_icon_for_file(full_path, is_dir)

    b64_path = base64.b64encode(full_path.encode("utf-8")).decode("ascii")
    menu_y = 32 + row * 98
    menu_x = 175 + col * 140
    items.append({
        "name": title,
        "b64": b64_path,
        "icon": icon_path,
        "menu_x": menu_x,
        "menu_y": menu_y
    })

print(json.dumps(items, ensure_ascii=False))

