#!/usr/bin/env python3
import sys, os, re, pwd, grp, stat, time, json, shutil, base64, subprocess, configparser
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gio, GdkPixbuf

if len(sys.argv) < 3:
    sys.exit(1)

action = sys.argv[1]
full_path = base64.b64decode(sys.argv[2]).decode("utf-8")
script_dir = os.path.dirname(os.path.abspath(__file__))

subprocess.run(["eww", "close", "context_menu"], stderr=subprocess.DEVNULL)

def format_size(num_bytes):
    raw_bytes = num_bytes
    if num_bytes < 1024:
        return f"{num_bytes} bytes"
    for unit in ["KB", "MB", "GB", "TB"]:
        num_bytes /= 1024.0
        if num_bytes < 1024.0:
            return f"{num_bytes:.1f} {unit} ({raw_bytes:,} bytes)"
    return f"{num_bytes:.1f} PB"

def resolve_pixbuf(target_path, size=56):
    icon_theme = Gtk.IconTheme.get_default()
    is_dir = os.path.isdir(target_path)
    icon_name = None

    if target_path.endswith(".desktop") and not is_dir and os.path.exists(target_path):
        cp = configparser.ConfigParser(interpolation=None)
        try:
            cp.read(target_path, encoding="utf-8")
            icon_name = cp["Desktop Entry"].get("Icon")
        except Exception:
            pass

    if icon_name and os.path.isfile(icon_name):
        try:
            return GdkPixbuf.Pixbuf.new_from_file_at_scale(icon_name, size, size, True)
        except Exception:
            pass

    candidates = []
    if icon_name:
        candidates.append(icon_name)
    if is_dir:
        candidates.append("folder")
    elif os.path.exists(target_path):
        content_type, _ = Gio.content_type_guess(target_path, None)
        gicon = Gio.content_type_get_icon(content_type)
        if hasattr(gicon, "get_names"):
            candidates.extend(gicon.get_names())
    candidates.append("text-x-generic")

    for name in candidates:
        try:
            pb = icon_theme.load_icon(name, size, 0)
            if pb:
                return pb
        except Exception:
            continue
    return None

def get_default_open_with(target_path, content_type, is_dir):
    if target_path.endswith(".desktop") and not is_dir:
        return "Application Launcher (Desktop Entry)"
    app_info = Gio.AppInfo.get_default_for_type(content_type, False)
    if app_info:
        app_name = app_info.get_display_name() or app_info.get_name()
        desktop_id = app_info.get_id()
        if desktop_id and desktop_id != app_name:
            return f"{app_name} ({desktop_id})"
        return app_name
    res = subprocess.run(
        ["xdg-mime", "query", "default", content_type],
        capture_output=True, text=True, check=False
    )
    val = res.stdout.strip()
    return val if (res.returncode == 0 and val) else "None (Not set)"

def build_preview(target_path, content_type, is_dir):
    if not os.path.exists(target_path):
        return {"mode": "none", "data": ""}

    if is_dir:
        try:
            entries = sorted(os.listdir(target_path))
            if not entries:
                return {"mode": "text", "data": "(Empty Directory)"}
            shown = entries[:12]
            suffix = f"\n... (+{len(entries) - 12} more items)" if len(entries) > 12 else ""
            return {"mode": "text", "data": "\n".join(shown) + suffix}
        except Exception as e:
            return {"mode": "text", "data": f"Cannot list directory: {e}"}

    if content_type.startswith("image/"):
        return {"mode": "image", "data": target_path}

    if content_type == "application/pdf" and shutil.which("pdftoppm"):
        out_prefix = "/tmp/eww_prop_pdf_prev"
        out_png = f"{out_prefix}.png"
        if os.path.exists(out_png):
            os.remove(out_png)
        res = subprocess.run(
            ["pdftoppm", "-png", "-f", "1", "-l", "1", "-scale-to", "360", "-singlefile", target_path, out_prefix],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        if res.returncode == 0 and os.path.exists(out_png):
            return {"mode": "image", "data": out_png}

    text_exts = (".desktop", ".py", ".sh", ".json", ".toml", ".kdl", ".md", ".conf", ".scss", ".yuck")
    if content_type.startswith("text/") or target_path.endswith(text_exts):
        try:
            with open(target_path, "r", encoding="utf-8", errors="replace") as f:
                lines = []
                for _ in range(12):
                    line = f.readline()
                    if not line:
                        break
                    lines.append(line.rstrip("\n"))
                more = "\n..." if f.readline() else ""
                content = "\n".join(lines) + more
                return {"mode": "text", "data": content if content.strip() else "(Empty File)"}
        except Exception as e:
            return {"mode": "text", "data": f"Preview error: {e}"}

    return {"mode": "none", "data": ""}

if action == "open":
    subprocess.Popen([os.path.join(script_dir, "launch.py"), sys.argv[2]], start_new_session=True)
elif action == "folder":
    subprocess.Popen(["gio", "open", os.path.dirname(full_path)], start_new_session=True)
elif action == "terminal":
    target_dir = full_path if os.path.isdir(full_path) else os.path.dirname(full_path)
    subprocess.Popen(["kitty", "--directory", target_dir], start_new_session=True)
elif action == "copy_path":
    subprocess.run(["wl-copy", full_path])
elif action == "copy_file":
    import urllib.parse
    uri = "file://" + urllib.parse.quote(full_path) + "\n"
    subprocess.run(["wl-copy", "--type", "text/uri-list"], input=uri.encode("utf-8"))
    subprocess.run(["notify-send", "Desktop", f"Copied file: {os.path.basename(full_path)}"])
elif action == "duplicate":
    parent = os.path.dirname(full_path)
    base, ext = os.path.splitext(os.path.basename(full_path))
    if os.path.isdir(full_path):
        base, ext = os.path.basename(full_path), ""
    dest = os.path.join(parent, f"{base} (Copy){ext}")
    idx = 2
    while os.path.exists(dest):
        dest = os.path.join(parent, f"{base} (Copy {idx}){ext}")
        idx += 1
    if os.path.isdir(full_path):
        shutil.copytree(full_path, dest)
    else:
        shutil.copy2(full_path, dest)
    subprocess.run(["eww", "poll", "desktop_items"], stderr=subprocess.DEVNULL)
elif action == "set_wallpaper":
    quickpaper = os.path.expanduser("~/.config/quickshell/quickpaper/commands.sh")
    if os.access(quickpaper, os.X_OK):
        subprocess.Popen(["bash", quickpaper, full_path], start_new_session=True)
    else:
        subprocess.Popen(
            ["awww", "img", full_path, "--transition-type", "grow", "--transition-fps", "60"],
            start_new_session=True
        )
        subprocess.Popen(["matugen", "image", full_path], start_new_session=True)
elif action == "trash":
    subprocess.run(["gio", "trash", full_path])
    subprocess.run(["eww", "poll", "desktop_items"], stderr=subprocess.DEVNULL)
elif action == "properties":
    rows = []
    preview_info = {"mode": "none", "data": ""}

    if os.path.exists(full_path):
        st = os.stat(full_path)
        is_dir = os.path.isdir(full_path)
        content_type, _ = Gio.content_type_guess(full_path, None)
        type_desc = Gio.content_type_get_description(content_type) or content_type

        rows.append(["Name:", os.path.basename(full_path)])
        rows.append(["Type:", f"{type_desc} ({content_type})"])
        if is_dir:
            try:
                count = len(os.listdir(full_path))
                rows.append(["Contents:", f"{count} items"])
            except Exception:
                rows.append(["Contents:", "Unreadable"])
        else:
            rows.append(["Size:", format_size(st.st_size)])

        rows.append(["Parent Dir:", os.path.dirname(full_path)])
        rows.append(["", ""])
        rows.append(["Accessed:", time.strftime('%a %d %b %Y %H:%M:%S', time.localtime(st.st_atime))])
        rows.append(["Modified:", time.strftime('%a %d %b %Y %H:%M:%S', time.localtime(st.st_mtime))])
        created_ts = getattr(st, "st_birthtime", st.st_ctime)
        rows.append(["Created:", time.strftime('%a %d %b %Y %H:%M:%S', time.localtime(created_ts))])
        rows.append(["", ""])

        owner = pwd.getpwuid(st.st_uid).pw_name
        group = grp.getgrgid(st.st_gid).gr_name
        perms = stat.filemode(st.st_mode)
        is_exec = bool(st.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
        rows.append(["Owner:", f"{owner} ({group})"])
        rows.append(["Permissions:", f"{perms}  |  Executable: {'Yes' if is_exec else 'No'}"])
        rows.append(["", ""])

        open_with_str = get_default_open_with(full_path, content_type, is_dir)
        rows.append(["Open With:", open_with_str])

        if full_path.endswith(".desktop") and not is_dir:
            cp = configparser.ConfigParser(interpolation=None)
            try:
                cp.read(full_path, encoding="utf-8")
                sec = cp["Desktop Entry"]
                if sec.get("Exec"):
                    clean_exec = re.sub(r'\s+%[fFuUdDnNickvm]', '', sec.get("Exec")).strip()
                    rows.append(["Command:", clean_exec])
            except Exception:
                pass

        preview_info = build_preview(full_path, content_type, is_dir)
    else:
        rows.append(["Name:", os.path.basename(full_path)])
        rows.append(["Status:", "File not found or broken symlink"])

    icon_file = ""
    pb = resolve_pixbuf(full_path, 56)
    if pb:
        icon_file = "/tmp/eww_prop_icon.png"
        pb.savev(icon_file, "png", [], [])

    subprocess.Popen([
        os.path.join(script_dir, "prop_dialog.py"),
        "FileProperties", icon_file,
        json.dumps(rows, ensure_ascii=False),
        json.dumps(preview_info, ensure_ascii=False)
    ], start_new_session=True)

