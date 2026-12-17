#!/usr/bin/env python3
import sys, os, re, shlex, base64, subprocess, configparser

if len(sys.argv) < 2:
    sys.exit(1)

full_path = base64.b64decode(sys.argv[1]).decode("utf-8")
if not os.path.exists(full_path):
    sys.exit(1)

# 【可选】自定义特定后缀的专属打开命令（优先级高于系统默认 MIME 关联）
# 如果不需要覆盖，留空或删掉对应条目即可，默认会走系统 xdg-mime / gio open
CUSTOM_EXT_APPS = {
    # ".py": ["wezterm", "start", "nvim"],
    # ".md": ["typora"],
}

if full_path.endswith(".desktop") and not os.path.isdir(full_path):
    res = subprocess.run(["gio", "launch", full_path])
    if res.returncode != 0:
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(full_path, encoding="utf-8")
        raw_exec = cp["Desktop Entry"].get("Exec", "")
        clean_exec = re.sub(r'\s+%[fFuUdDnNickvm]', '', raw_exec).strip()
        if clean_exec:
            subprocess.Popen(shlex.split(clean_exec), start_new_session=True)
else:
    ext = os.path.splitext(full_path)[1].lower()
    if ext in CUSTOM_EXT_APPS:
        subprocess.Popen(CUSTOM_EXT_APPS[ext] + [full_path], start_new_session=True)
    else:
        # 优先使用 gio open（严格遵循 ~/.config/mimeapps.list 默认应用关联），失败回退 xdg-open
        res = subprocess.run(["gio", "open", full_path])
        if res.returncode != 0:
            subprocess.Popen(["xdg-open", full_path], start_new_session=True)
