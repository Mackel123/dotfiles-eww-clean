#!/usr/bin/env python3
import sys, os, json, base64, subprocess

cmd = sys.argv[1]

def get_list():
    res = subprocess.run(["eww", "get", "selected_list"], capture_output=True, text=True)
    try:
        return json.loads(res.stdout.strip() or "[]")
    except Exception:
        return []

def set_list(lst):
    subprocess.run(["eww", "update", f"selected_list={json.dumps(lst)}"], stderr=subprocess.DEVNULL)

if cmd == "toggle":
    b64 = sys.argv[2]
    lst = get_list()
    if b64 in lst:
        lst.remove(b64)
    else:
        lst.append(b64)
    set_list(lst)

elif cmd == "prepare_rclick":
    b64 = sys.argv[2]
    menu_y = sys.argv[3]
    lst = get_list()
    # 如果右键点击的图标不在已多选列表里，则单选它；如果在列表里，保留所有多选项
    if b64 not in lst:
        lst = [b64]
        set_list(lst)
    subprocess.run(["eww", "close", "context_menu"], stderr=subprocess.DEVNULL)
    subprocess.run(["eww", "update", f"selected_b64={b64}"], stderr=subprocess.DEVNULL)
    subprocess.run(["eww", "open", "context_menu", "--pos", f"155x{menu_y}"], stderr=subprocess.DEVNULL)

elif cmd == "compress":
    subprocess.run(["eww", "close", "context_menu"], stderr=subprocess.DEVNULL)
    lst = get_list()
    if not lst and len(sys.argv) > 2 and sys.argv[2]:
        lst = [sys.argv[2]]
    script_dir = os.path.dirname(os.path.abspath(__file__))
    subprocess.Popen([os.path.join(script_dir, "compress_dialog.py"), json.dumps(lst)], start_new_session=True)

elif cmd == "trash_selected":
    subprocess.run(["eww", "close", "context_menu"], stderr=subprocess.DEVNULL)
    lst = get_list()
    if not lst and len(sys.argv) > 2 and sys.argv[2]:
        lst = [sys.argv[2]]
    for b64 in lst:
        path = base64.b64decode(b64).decode("utf-8")
        if os.path.exists(path):
            subprocess.run(["gio", "trash", path])
    set_list([])
    subprocess.run(["eww", "poll", "desktop_items"], stderr=subprocess.DEVNULL)

