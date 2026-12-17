#!/usr/bin/env python3
import os, shutil, urllib.parse, subprocess

desktop_dir = os.path.expanduser("~/Desktop")
os.makedirs(desktop_dir, exist_ok=True)

def get_unique_dest(dest_dir, name):
    target = os.path.join(dest_dir, name)
    if not os.path.exists(target):
        return target
    base, ext = os.path.splitext(name)
    idx = 1
    while True:
        candidate = os.path.join(dest_dir, f"{base} ({idx}){ext}")
        if not os.path.exists(candidate):
            return candidate
        idx += 1

# 1. 优先读取标准文件剪贴板格式 (text/uri-list)
res = subprocess.run(["wl-paste", "--type", "text/uri-list"], capture_output=True, text=True)
raw_data = res.stdout.strip()

# 2. 若无 uri-list，回退读取纯文本（兼容直接复制的文件绝对路径）
if res.returncode != 0 or not raw_data:
    res = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, text=True)
    raw_data = res.stdout.strip()

copied_count = 0
for line in raw_data.splitlines():
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    if line.startswith("file://"):
        src_path = urllib.parse.unquote(urllib.parse.urlparse(line).path)
    else:
        src_path = os.path.expanduser(line)

    if os.path.exists(src_path):
        dest_path = get_unique_dest(desktop_dir, os.path.basename(src_path))
        try:
            if os.path.isdir(src_path):
                shutil.copytree(src_path, dest_path)
            else:
                shutil.copy2(src_path, dest_path)
            copied_count += 1
        except Exception as e:
            subprocess.run(["notify-send", "Desktop Paste Failed", str(e)])

if copied_count > 0:
    subprocess.run(["eww", "poll", "desktop_items"], stderr=subprocess.DEVNULL)
    subprocess.run(["notify-send", "Desktop", f"Pasted {copied_count} item(s) to Desktop"])

