#!/usr/bin/env python3
import sys, os, json, shutil, base64, tempfile, subprocess, gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk

if len(sys.argv) < 3:
    sys.exit(1)

mode = sys.argv[1]
b64_list = json.loads(sys.argv[2])
paths = [base64.b64decode(x).decode("utf-8") for x in b64_list if x]
paths = [p for p in paths if os.path.exists(p)]
if not paths:
    sys.exit(1)

desktop_dir = os.path.expanduser("~/Desktop")

def get_stem(filepath):
    name = os.path.basename(filepath)
    for ext in (".tar.gz", ".tar.xz", ".tar.bz2", ".tgz"):
        if name.lower().endswith(ext):
            return name[:-len(ext)]
    return os.path.splitext(name)[0]

def unique_dir(base_path):
    if not os.path.exists(base_path):
        return base_path
    idx = 1
    while True:
        cand = f"{base_path} ({idx})"
        if not os.path.exists(cand):
            return cand
        idx += 1

def ask_password(archive_name):
    dlg = Gtk.Dialog(title="PasswordPrompt", flags=0)
    dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
    dlg.set_default_size(360, 120)
    dlg.set_border_width(14)
    box = dlg.get_content_area()
    box.set_spacing(8)
    lbl = Gtk.Label()
    lbl.set_markup(f"<b>Password required for:</b>\n{archive_name}")
    lbl.set_xalign(0)
    entry = Gtk.Entry()
    entry.set_visibility(False)
    entry.connect("activate", lambda _: dlg.response(Gtk.ResponseType.OK))
    box.add(lbl)
    box.add(entry)
    dlg.show_all()
    resp = dlg.run()
    pwd = entry.get_text()
    dlg.destroy()
    while Gtk.events_pending():
        Gtk.main_iteration()
    return pwd if resp == Gtk.ResponseType.OK else None

def is_encrypted_7z(archive_path):
    bin_7z = shutil.which("7z") or shutil.which("7zz")
    if not bin_7z:
        return False
    res = subprocess.run([bin_7z, "l", "-slt", "-p", archive_path], capture_output=True, text=True)
    return "Encrypted = +" in res.stdout or "Wrong password" in res.stderr or "Cannot open encrypted" in res.stderr

def extract_single(archive_path, dest_dir):
    os.makedirs(dest_dir, exist_ok=True)
    lower = archive_path.lower()
    bin_7z = shutil.which("7z") or shutil.which("7zz")

    # tar 系列
    if lower.endswith((".tar", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2")):
        subprocess.run(["tar", "-xf", archive_path, "-C", dest_dir], check=False)
        return

    # rar 专用优先
    if lower.endswith(".rar") and shutil.which("unrar"):
        test = subprocess.run(["unrar", "t", "-p-", archive_path], capture_output=True, text=True)
        pwd = ""
        if "password" in test.stderr.lower() or test.returncode != 0:
            pwd = ask_password(os.path.basename(archive_path))
            if pwd is None:
                return
        cmd = ["unrar", "x", "-o+", f"-p{pwd}" if pwd else "-p-", archive_path, dest_dir + "/"]
        subprocess.run(cmd, check=False)
        return

    # 通用 7z 处理 (zip / 7z / rar / iso 等)
    if bin_7z:
        pwd = ""
        if is_encrypted_7z(archive_path):
            pwd = ask_password(os.path.basename(archive_path))
            if pwd is None:
                return
        cmd = [bin_7z, "x", "-y", f"-o{dest_dir}"]
        if pwd:
            cmd.append(f"-p{pwd}")
        else:
            cmd.append("-p")
        cmd.append(archive_path)
        subprocess.run(cmd, check=False)
    elif lower.endswith(".zip") and shutil.which("unzip"):
        subprocess.run(["unzip", "-o", archive_path, "-d", dest_dir], check=False)

if mode == "extract_here":
    for p in paths:
        extract_single(p, desktop_dir)
elif mode == "extract_folder":
    for p in paths:
        target = unique_dir(os.path.join(desktop_dir, get_stem(p)))
        extract_single(p, target)
elif mode == "extract_each":
    for p in paths:
        target = unique_dir(os.path.join(desktop_dir, get_stem(p)))
        extract_single(p, target)
elif mode.startswith("quick_"):
    fmt = mode.replace("quick_", "")
    base_name = get_stem(paths[0]) if len(paths) == 1 else "Archive"
    out_file = os.path.join(desktop_dir, f"{base_name}.{fmt}")
    idx = 1
    while os.path.exists(out_file):
        out_file = os.path.join(desktop_dir, f"{base_name} ({idx}).{fmt}")
        idx += 1
    rel_names = [os.path.basename(p) for p in paths]
    if fmt == "zip":
        subprocess.run(["zip", "-r", out_file] + rel_names, cwd=desktop_dir)
    elif fmt == "tar.gz":
        subprocess.run(["tar", "-czf", out_file] + rel_names, cwd=desktop_dir)
    elif fmt == "tar":
        subprocess.run(["tar", "-cf", out_file] + rel_names, cwd=desktop_dir)
    elif fmt == "7z":
        bin_7z = shutil.which("7z") or shutil.which("7zz")
        if bin_7z:
            subprocess.run([bin_7z, "a", out_file] + rel_names, cwd=desktop_dir)
    elif fmt == "rar" and shutil.which("rar"):
        subprocess.run(["rar", "a", "-ep1", out_file] + rel_names, cwd=desktop_dir)

subprocess.run(["eww", "poll", "desktop_items"], stderr=subprocess.DEVNULL)
subprocess.run(["eww", "update", "selected_list=[]"], stderr=subprocess.DEVNULL)

