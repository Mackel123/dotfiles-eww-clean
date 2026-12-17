#!/usr/bin/env python3
import json
import os
import re
import urllib.request

ARIA2_URL = "http://localhost:6800/jsonrpc"
ARIA2_SECRET = ""
QBIT_URL = "http://localhost:8080"
HISTORY_FILE = os.path.expanduser("~/.cache/waybar_download_history.json")
COLORS_CSS = os.path.expanduser("~/.config/niri/waybar/colors.css")
MAX_HISTORY = 8

def get_matugen_colors():
    """直接从 ~/.config/niri/waybar/colors.css 动态读取颜色"""
    colors = {}
    if os.path.exists(COLORS_CSS):
        with open(COLORS_CSS, "r", encoding="utf-8") as f:
            content = f.read()
        for key in ("primary", "on_primary", "outline"):
            match = re.search(rf"@define-color\s+{key}\s+(#[0-9a-fA-F]{{6,8}});", content)
            if match:
                colors[key] = match.group(1)
    return colors

def format_size(size_bytes):
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size_bytes < 1024:
            return f"{size_bytes:.1f}{unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f}PB"

def to_pure_ascii(text):
    """过滤非 ASCII 字符，确保 JetBrainsMono NF 下每个字符严格占 1 列，边框笔直不偏移"""
    cleaned = "".join(ch if 32 <= ord(ch) <= 126 else "_" for ch in text)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "Download_Task"

def escape_pango(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def span(text, fg=None, bg=None, bold=False):
    attrs = []
    if fg:
        attrs.append(f"foreground='{fg}'")
    if bg:
        attrs.append(f"background='{bg}'")
    if bold:
        attrs.append("font_weight='bold'")
    return f"<span {' '.join(attrs)}>{text}</span>" if attrs else text

def get_aria2_tasks():
    active_tasks, completed_tasks = [], []
    def rpc_call(method, params=None):
        params = params or []
        if ARIA2_SECRET:
            params.insert(0, f"token:{ARIA2_SECRET}")
        payload = json.dumps({"jsonrpc": "2.0", "id": "waybar", "method": method, "params": params}).encode('utf-8')
        req = urllib.request.Request(ARIA2_URL, data=payload, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return json.loads(resp.read().decode('utf-8')).get('result', [])

    try:
        for t in rpc_call("aria2.tellActive"):
            total = int(t.get('totalLength', 0))
            completed = int(t.get('completedLength', 0))
            speed = int(t.get('downloadSpeed', 0))
            pct = (completed / total * 100) if total > 0 else 0
            name = "Unknown_Task"
            if t.get('bittorrent') and t['bittorrent'].get('info'):
                name = t['bittorrent']['info'].get('name', name)
            elif t.get('files') and t['files'][0].get('path'):
                name = os.path.basename(t['files'][0]['path'])
            active_tasks.append({"client": "aria2", "name": name, "progress": pct, "speed": speed})

        for t in rpc_call("aria2.tellStopped", [0, 10]):
            if t.get('status') == 'complete':
                name = "Unknown_Task"
                if t.get('bittorrent') and t['bittorrent'].get('info'):
                    name = t['bittorrent']['info'].get('name', name)
                elif t.get('files') and t['files'][0].get('path'):
                    name = os.path.basename(t['files'][0]['path'])
                completed_tasks.append(f"[aria2] {name}")
    except Exception:
        pass
    return active_tasks, completed_tasks

def get_qbit_tasks():
    active_tasks, completed_tasks = [], []
    try:
        req = urllib.request.Request(f"{QBIT_URL}/api/v2/torrents/info")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            torrents = json.loads(resp.read().decode('utf-8'))
        for t in torrents:
            state = t.get('state', '')
            name = t.get('name', 'Unknown_Torrent')
            if state in ['downloading', 'metaDL', 'forcedDL', 'stalledDL', 'allocating']:
                active_tasks.append({"client": "qBit", "name": name, "progress": t.get('progress', 0) * 100, "speed": t.get('dlspeed', 0)})
            elif state in ['uploading', 'stalledUP', 'pausedUP', 'forcedUP', 'queuedUP']:
                completed_tasks.append(f"[qBit] {name}")
    except Exception:
        pass
    return active_tasks, completed_tasks

def update_history(new_completed):
    history = []
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, 'r', encoding='utf-8') as f:
                history = json.load(f)
        except Exception:
            pass
    for item in new_completed:
        if item not in history:
            history.insert(0, item)
    history = history[:MAX_HISTORY]
    try:
        os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)
        with open(HISTORY_FILE, 'w', encoding='utf-8') as f:
            json.dump(history, f, ensure_ascii=False)
    except Exception:
        pass
    return history

def build_box_rows(tasks, colors, inner_w=46):
    """使用 JetBrainsMono NF 无缝连续直角边框 ┌─┐│└┘"""
    c_border = colors.get("outline")
    c_pri = colors.get("primary")
    c_on_pri = colors.get("on_primary")

    title_badge = span("  Downloading ", fg=c_on_pri, bg=c_pri, bold=True)
    top_border = span(f"┌{'─' * inner_w}┐", c_border)
    bot_border = span(f"└{'─' * inner_w}┘", c_border)

    box_rows = [title_badge, top_border]

    for idx, t in enumerate(tasks):
        raw_prefix = f" [{t['client']}] "
        ascii_name = to_pure_ascii(t['name'])
        max_name_len = inner_w - len(raw_prefix) - 1
        if len(ascii_name) > max_name_len:
            ascii_name = ascii_name[:max_name_len - 3] + "..."

        plain_line1 = raw_prefix + ascii_name
        pad1 = " " * max(0, inner_w - len(plain_line1))
        row1 = (
            span("│", c_border)
            + span(raw_prefix, c_pri, bold=True)
            + escape_pango(ascii_name)
            + pad1
            + span("│", c_border)
        )
        box_rows.append(row1)

        bar_len = 16
        filled = int(round(t['progress'] / 100 * bar_len))
        empty = bar_len - filled

        plain_stats = f" {'█' * bar_len}  {t['progress']:5.1f}%  {format_size(t['speed']):>8}/s"
        colored_stats = (
            f" {span('█' * filled, c_pri)}{span('░' * empty, c_border)}"
            f"  <b>{t['progress']:5.1f}%</b>  {format_size(t['speed']):>8}/s"
        )
        pad2 = " " * max(0, inner_w - len(plain_stats))

        row2 = span("│", c_border) + colored_stats + pad2 + span("│", c_border)
        box_rows.append(row2)

        if idx < len(tasks) - 1:
            box_rows.append(span("│", c_border) + (" " * inner_w) + span("│", c_border))

    box_rows.append(bot_border)
    return box_rows

def main():
    a_act, a_comp = get_aria2_tasks()
    q_act, q_comp = get_qbit_tasks()
    all_active = a_act + q_act
    history = update_history(a_comp + q_comp)

    if not all_active:
        print(json.dumps({"text": "", "tooltip": "", "class": "idle"}))
        return

    colors = get_matugen_colors()
    all_active.sort(key=lambda x: x['speed'], reverse=True)
    top = all_active[0]
    short_name = (top['name'][:18] + '...') if len(top['name']) > 18 else top['name']
    extra = f" (+{len(all_active)-1})" if len(all_active) > 1 else ""
    text = f" {short_name} {top['progress']:.0f}%{extra}"

    box_rows = build_box_rows(all_active, colors)
    tooltip_lines = box_rows + [
        "",
        span("Recent History:", fg=colors.get("primary"), bold=True)
    ]
    max_hist_len = 48
    if history:
        for h in history:
            clean_h = f"✓ {to_pure_ascii(h)}"
            if len(clean_h) > max_hist_len:
                clean_h = clean_h[:max_hist_len - 3] + "..."
            tooltip_lines.append(escape_pango(clean_h))
    else:
        tooltip_lines.append("No recent downloads")

    full_tooltip = f"<span font_family='JetBrainsMono NF, JetBrainsMono Nerd Font, monospace'>{chr(10).join(tooltip_lines)}</span>"

    print(json.dumps({
        "text": text,
        "tooltip": full_tooltip,
        "class": "downloading"
    }, ensure_ascii=False))

if __name__ == "__main__":
    main()
