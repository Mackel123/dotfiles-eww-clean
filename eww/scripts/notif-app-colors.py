#!/usr/bin/env python3
"""Attach Matugen-derived accent colors to notification JSON.

For each distinct app, Matugen samples its icon (scheme-content, dark) and the
primary color is used for the notification's left border. Secondary/tertiary
roles are used only to avoid assigning the same color to two apps. Results are
cached per app so the same app always keeps the same border color.
"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

CACHE_FILE = Path.home() / ".cache" / "eww-notif-app-colors.json"
COLORS_FILE = Path.home() / ".config" / "eww" / "colors.scss"
FALLBACK = ["#feb877", "#e2c0a5", "#c2cb98", "#ffb4ab"]


def load_cache():
    try:
        data = json.loads(CACHE_FILE.read_text())
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, str) and v.startswith("#")}
    except Exception:
        pass
    return {}


def save_cache(cache):
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2))
        tmp.replace(CACHE_FILE)
    except Exception:
        pass


def fallback_palette():
    colors = []
    try:
        text = COLORS_FILE.read_text()
        for i in range(1, 5):
            m = re.search(rf"\$notif_app_{i}\s*:\s*(#[0-9a-fA-F]{{6}})", text)
            if m:
                colors.append(m.group(1))
    except Exception:
        pass
    return colors or FALLBACK[:]


def hash_index(key, n):
    h = int(hashlib.sha256(key.encode()).hexdigest()[:8], 16)
    return h % n


def matugen_scheme(icon_path):
    matugen = shutil.which("matugen")
    if not matugen or not icon_path or not Path(icon_path).is_file():
        return []
    try:
        p = subprocess.run(
            [matugen, "image", icon_path, "--dry-run", "--json", "hex", "--type", "scheme-content"],
            capture_output=True, text=True, timeout=3,
        )
        data = json.loads(p.stdout)
        c = data["colors"]
        out = []
        for role in ("primary", "secondary", "tertiary", "error"):
            value = c.get(role, {}).get("default", {}).get("color") or c.get(role, {}).get("default", {}).get("hex")
            if value:
                out.append(value)
        return out
    except Exception:
        return []



def otp_for(item):
    if str(item.get("app") or "").upper() != "THUNDERBIRD":
        return ""
    summary = str(item.get("summary") or "")
    match = re.search(r"(?:验证码|OTP|code)\s*[:：]?\s*([A-Za-z0-9-]{4,8})", summary, re.I)
    return match.group(1).strip("-") if match else ""

def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return

    if not isinstance(data, dict):
        print(json.dumps(data, ensure_ascii=False))
        return

    buckets = [data.get(k, []) for k in ("today", "yesterday", "older")]
    # Collect one representative item per app in a stable order.
    apps = {}
    for items in buckets:
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("app") or item.get("desktop_entry") or "unknown")
                if key not in apps:
                    apps[key] = item

    cache = load_cache()
    used = {v.lower() for v in cache.values()}
    order = sorted(apps)

    def news_class(app):
        if not app.upper().startswith("NEWS"):
            return ""
        if "时政" in app:
            return "news-politics"
        if "经济" in app:
            return "news-economy"
        if "社会" in app:
            return "news-society"
        if "自然灾害" in app:
            return "news-disaster"
        if "刑事" in app:
            return "news-crime"
        return "news-general"

    for items in buckets:
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    cls = news_class(str(item.get("app") or ""))
                    item["is_news"] = bool(cls)
                    item["news_class"] = cls
                    item["otp"] = otp_for(item)

    for app in order:
        if app in cache:
            continue
        item = apps[app]
        options = matugen_scheme(item.get("icon_path") or "")
        chosen = None
        for color in options:
            if color.lower() not in used:
                chosen = color
                break
        if not chosen:
            palette = fallback_palette()
            for color in palette:
                if color.lower() not in used:
                    chosen = color
                    break
        if not chosen:
            palette = fallback_palette()
            chosen = palette[hash_index(app, len(palette))]
        cache[app] = chosen
        used.add(chosen.lower())

    for items in buckets:
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict):
                key = str(item.get("app") or item.get("desktop_entry") or "unknown")
                item["app_color"] = cache.get(key) or fallback_palette()[0]
                item.setdefault("otp", "")

    save_cache(cache)
    print(json.dumps(data, ensure_ascii=False))


if __name__ == "__main__":
    main()
