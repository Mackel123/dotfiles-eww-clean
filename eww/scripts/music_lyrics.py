#!/usr/bin/env python3
"""Return three current/preview lyric lines for the Eww music card.

Reuses the existing Waybar music module's local/online LRC discovery and cache,
so Eww and Waybar show the same lyrics. Falls back to a three-line placeholder
for instrumental tracks or when no synced lyric is available.
"""
import html
import importlib.util
import json
import re
import subprocess
from pathlib import Path

WAYBAR_MODULE = Path.home() / ".config/niri/waybar/modules/waybar-music-ascii.py"


def fallback(line1="♪", line2="Instrumental", line3="♪"):
    return {"line1": line1, "line2": line2, "line3": line3, "active": 1}


def module():
    try:
        spec = importlib.util.spec_from_file_location("waybar_music_ascii", str(WAYBAR_MODULE))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def parse_lrc(content, position):
    entries = []
    for raw in content.splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^\[[a-zA-Z0-9_-]+:.*\]$", line):
            continue
        times = re.findall(r"\[(\d+):(\d+(?:[.:]\d+)?)\]", line)
        if not times:
            continue
        text = re.sub(r"\[[^\]]*\]", "", line)
        text = html.unescape(text).strip()
        if not text:
            continue
        for minutes, seconds in times:
            try:
                stamp = int(minutes) * 60 + float(seconds.replace(":", "."))
            except ValueError:
                continue
            entries.append((stamp, text))
    if not entries:
        return None
    entries.sort(key=lambda item: item[0])
    current = 0
    for i, (stamp, _text) in enumerate(entries):
        if stamp <= position:
            current = i
        else:
            break
    prev_line = entries[current - 1][1] if current > 0 else ""
    current_line = entries[current][1] if entries else ""
    next_line = entries[current + 1][1] if current + 1 < len(entries) else ""
    return {"line1": prev_line, "line2": current_line, "line3": next_line, "active": 1}


def main():
    try:
        title = subprocess.check_output(["playerctl", "metadata", "title"], text=True, stderr=subprocess.DEVNULL).strip()
        artist = subprocess.check_output(["playerctl", "metadata", "artist"], text=True, stderr=subprocess.DEVNULL).strip()
        pos = float(subprocess.check_output(["playerctl", "position"], text=True, stderr=subprocess.DEVNULL).strip())
    except Exception:
        print(json.dumps(fallback("Not playing", "", ""), ensure_ascii=False))
        return
    if not title:
        print(json.dumps(fallback("Not playing", "", ""), ensure_ascii=False))
        return

    wm = module()
    if wm is None:
        print(json.dumps(fallback(), ensure_ascii=False))
        return
    try:
        path = wm.find_lrc_file(title, artist)
    except Exception:
        path = None
    if path is not None:
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
            parsed = parse_lrc(content, pos)
            if parsed:
                print(json.dumps(parsed, ensure_ascii=False))
                return
        except Exception:
            pass
    print(json.dumps(fallback(), ensure_ascii=False))


if __name__ == "__main__":
    main()
