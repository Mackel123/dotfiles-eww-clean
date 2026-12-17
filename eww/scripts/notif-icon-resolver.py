#!/usr/bin/env python3
"""Resolve desktop-app/icon names to image files for the Eww notification view."""
import json
import os
import sys
from pathlib import Path

CACHE_FILE = Path.home() / ".cache/eww-notif-icons.json"


def main():
    try:
        keys = json.load(sys.stdin)
    except Exception:
        keys = []
    if not isinstance(keys, list):
        keys = []
    keys = [str(k) for k in keys if isinstance(k, str) and k]

    cache = {}
    try:
        if CACHE_FILE.exists():
            loaded = json.loads(CACHE_FILE.read_text())
            if isinstance(loaded, dict):
                cache = {str(k): v for k, v in loaded.items() if isinstance(v, str)}
    except Exception:
        cache = {}

    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk, Gio

        Gtk.init_check([])
        theme = Gtk.IconTheme.get_default()
    except Exception:
        print(json.dumps(cache, ensure_ascii=False))
        return

    def find_icon(key):
        if not key:
            return ""
        candidates = []
        if os.path.isabs(key) and os.path.isfile(key):
            return key
        if key.startswith("file://"):
            path = key[7:]
            if os.path.isfile(path):
                return path
        if key.endswith(".desktop"):
            try:
                info = Gio.DesktopAppInfo.new(key)
                if info:
                    icon = info.get_icon()
                    if isinstance(icon, Gio.ThemedIcon):
                        candidates.extend(icon.get_names())
                    elif isinstance(icon, Gio.FileIcon):
                        path = icon.get_file().get_path()
                        if path and os.path.isfile(path):
                            return path
                    else:
                        candidates.append(icon.to_string())
            except Exception:
                pass
        candidates.append(key)
        for name in candidates:
            if not name:
                continue
            if os.path.isabs(name) and os.path.isfile(name):
                return name
            if name.startswith("file://") and os.path.isfile(name[7:]):
                return name[7:]
            for size in (64, 48, 32, 128, 256):
                try:
                    info = theme.lookup_icon(name, size, Gtk.IconLookupFlags.GENERIC_FALLBACK)
                except Exception:
                    info = None
                if info:
                    filename = info.get_filename()
                    if filename and os.path.isfile(filename):
                        return filename
        return ""

    changed = False
    for key in keys:
        if key in cache and cache[key]:
            continue
        path = find_icon(key)
        if path:
            cache[key] = path
            changed = True
    if changed:
        try:
            CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(cache, ensure_ascii=False))
            tmp.replace(CACHE_FILE)
        except Exception:
            pass
    print(json.dumps(cache, ensure_ascii=False))


if __name__ == "__main__":
    main()
