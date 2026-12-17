#!/usr/bin/env python3
import sys, os, shutil, tempfile, subprocess

if len(sys.argv) < 2:
    sys.exit(1)

kind = sys.argv[1]
desktop_dir = os.path.expanduser("~/Desktop")
os.makedirs(desktop_dir, exist_ok=True)
script_dir = os.path.dirname(os.path.abspath(__file__))

def unique_path(base_name, ext=""):
    candidate = os.path.join(desktop_dir, f"{base_name}{ext}")
    if not os.path.exists(candidate):
        return candidate
    idx = 1
    while True:
        candidate = os.path.join(desktop_dir, f"{base_name} ({idx}){ext}")
        if not os.path.exists(candidate):
            return candidate
        idx += 1

created_path = ""
if kind == "folder":
    created_path = unique_path("New Folder")
    os.makedirs(created_path, exist_ok=True)
elif kind == "txt":
    created_path = unique_path("New Document", ".txt")
    open(created_path, "w", encoding="utf-8").close()
elif kind == "md":
    created_path = unique_path("New Note", ".md")
    with open(created_path, "w", encoding="utf-8") as f:
        f.write("# New Note\n")
elif kind in ("odt", "xlsx", "pptx"):
    names = {"odt": "New Document", "xlsx": "New Spreadsheet", "pptx": "New Presentation"}
    created_path = unique_path(names[kind], f".{kind}")
    if shutil.which("libreoffice"):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_txt = os.path.join(tmpdir, "blank.txt")
            open(src_txt, "w").close()
            subprocess.run(
                ["libreoffice", "--headless", "--convert-to", kind, "--outdir", tmpdir, src_txt],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            generated = os.path.join(tmpdir, f"blank.{kind}")
            if os.path.exists(generated):
                shutil.move(generated, created_path)
            else:
                open(created_path, "wb").close()
    else:
        open(created_path, "wb").close()

subprocess.run(["eww", "poll", "desktop_items"], stderr=subprocess.DEVNULL)

if created_path and os.path.exists(created_path):
    subprocess.Popen([os.path.join(script_dir, "rename_dialog.py"), created_path], start_new_session=True)

