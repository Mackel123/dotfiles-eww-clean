#!/usr/bin/env python3
import math
import time
import subprocess
import urllib
import json
import hashlib
import html
import re
import os
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.parse import quote, unquote
# ----------------- 可调参数 -----------------
MAX_LENGTH = 30          # bar 上滚动文本宽度（列数）
TOOLTIP_MAX_LEN = 38     # Tooltip 右侧文本最大显示宽度（列数，对齐进度条）
SCROLL_STEP = 3          # 每次调用滚动几个字符
ART_SIZE = 11            # 专辑 ASCII 图形高度（行数，宽度会自动设为 2 倍）
CAVA_BARS = 25           # Tooltip 中 cava 波形柱数
STATE_FILE = Path("/tmp/waybar-music-state.json")
ART_CACHE_DIR = Path("/tmp/waybar-music-art")
COLORS_FILE = Path.home() / ".config/niri/waybar/colors.css"
FONT_FAMILY = "Maple Mono NF CN" 
TOOLTIP_FONT_SIZE = 10
TOOLTIP_WIDTH = 32
PLAYLIST_ITEMS = 10                # 播放列表固定显示曲目数
LYRIC_LINES = 6                    # 歌词框内显示行数（建议奇数，当前句居中高亮）
MUSIC_DIR = Path.home() / "ArchDisk/Music"  # 本地音乐根目录（用于查找同名 .lrc 歌词文件）
LYRIC_CACHE_DIR = Path("/tmp/waybar-music-lyrics")
META_CACHE_DIR = "/tmp/waybar-music-meta"
os.makedirs(META_CACHE_DIR, exist_ok=True)

# -------------------------------------------

# Matugen 未生成时的兜底色
DEFAULT_COLORS = {
    "primary": "#a6e3a1",
    "secondary": "#89b4fa",
    "tertiary": "#f5c2e7",
    "on_surface": "#cdd6f4",
    "on_surface_variant": "#bac2de",
    "surface_container": "#313244",
    "outline": "#6c7086",
    "outline_variant": "#585b70",
}


def load_colors():
    merged = dict(DEFAULT_COLORS)
    try:
        css_text = COLORS_FILE.read_text(encoding="utf-8")
        matches = re.findall(r"@define-color\s+([\w-]+)\s+(#[0-9a-fA-F]{6,8})\s*;", css_text)
        for key, hex_val in matches:
            # 统一将连字符转为下划线（例如 on-surface -> on_surface），以匹配脚本中的键名
            normalized_key = key.replace("-", "_")
            merged[normalized_key] = hex_val
    except Exception:
        pass
    return merged


def esc(text):
    """Pango markup 转义，只处理 & < >。"""
    return html.escape(str(text), quote=False)


def span(text, color, font=FONT_FAMILY):
    """把文本包成 Pango span，文本会被转义。"""
    if not text:
        return ""
    return f'<span font_family="{font}" foreground="{color}">{esc(text)}</span>'


def char_width(ch):
    """计算单个字符的等宽终端显示宽度（中文/全角为2，英文/半角为1）。"""
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def str_width(s):
    return sum(char_width(c) for c in s)

def get_marquee_text(text, max_cols, offset, pad=False):  # 关键修改：默认改为 False
    """如果文本视觉宽度超过 max_cols，按 offset 循环滚动截取；否则原样返回。"""
    if not text:
        return ""
        
    w_total = str_width(text)
    if w_total <= max_cols:
        return text

    loop_str = text + "   "
    n = len(loop_str)
    start_idx = offset % n

    res = []
    cur_w = 0
    for i in range(n):
        ch = loop_str[(start_idx + i) % n]
        w = char_width(ch)
        if cur_w + w > max_cols:
            break
        res.append(ch)
        cur_w += w
        
    return "".join(res)


def run(cmd):
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def clean_line(s):
    """清除换行符、替换易导致宽度溢出的全角括号并过滤异常宽符号。"""
    if not s:
        return ""
    # 把全角括号转为半角，减少字体回退导致的宽度溢出
    s = s.replace("（", "(").replace("）", ")").replace("【", "[").replace("】", "]")
    # 过滤掉 Emoji 等占宽异常的增补平面字符（保留正常中英文、日韩文及常用标点）
    s = "".join(ch for ch in s if ord(ch) < 0x1F000)
    return " ".join(s.split())


def get_active_player():
    """多播放器并存时，优先返回状态为 Playing 的播放器名称；若都在暂停则返回第一个。"""
    players_raw = run(["playerctl", "-l"])
    if not players_raw:
        return ""
    players = [p.strip() for p in players_raw.splitlines() if p.strip()]
    for p in players:
        if clean_line(run(["playerctl", "-p", p, "status"])) == "Playing":
            return p
    return players[0]

def get_status():
    player = get_active_player()
    p_args = ["-p", player] if player else []

    status = clean_line(run(["playerctl", *p_args, "status"]))
    if status not in ("Playing", "Paused"):
        return status, "", "", "", "", "", ""
    artist = clean_line(run(["playerctl", *p_args, "metadata", "artist"]))
    title = clean_line(run(["playerctl", *p_args, "metadata", "title"]))
    album = clean_line(run(["playerctl", *p_args, "metadata", "album"]))
    art_url = clean_line(run(["playerctl", *p_args, "metadata", "mpris:artUrl"]))
    duration_us = clean_line(run(["playerctl", *p_args, "metadata", "mpris:length"]))
    position_sec = clean_line(run(["playerctl", *p_args, "position"]))
    return status, artist, title, album, art_url, duration_us, position_sec


def get_next_track():
    """尝试获取下一首歌曲名称（兼容 MPD/mpc 与支持队列的播放器）。"""
    next_song = clean_line(run(["mpc", "queued"]))
    if next_song:
        return next_song
    current = clean_line(run(["mpc", "current"]))
    playlist = run(["mpc", "playlist"])
    if current and playlist:
        lines = [clean_line(x) for x in playlist.splitlines() if x.strip()]
        if current in lines:
            idx = lines.index(current)
            if idx + 1 < len(lines):
                return lines[idx + 1]
    return "Queue unavailable"


def fit_text_width(text, max_cols):
    """按视觉列宽截断文本，超出部分加省略号，保证绝不撑破容器折行。"""
    if not text:
        return ""
    if str_width(text) <= max_cols:
        return text
    res = []
    cur_w = 0
    for ch in text:
        w = char_width(ch)
        if cur_w + w > max_cols - 2:
            break
        res.append(ch)
        cur_w += w
    return "".join(res) + ".."


def center_text_cols(text, total_cols):
    """按视觉列宽居中文本（兼容中英文混排）。"""
    t = fit_text_width(text, total_cols)
    w = str_width(t)
    left_pad = max(0, (total_cols - w) // 2)
    right_pad = max(0, total_cols - w - left_pad)
    return (" " * left_pad) + t + (" " * right_pad)


HISTORY_FILE = Path("/tmp/waybar-music-history.json")

def get_playlist_lines(current_title, artist, total_cols, colors, limit=10):
    history = []
    if HISTORY_FILE.exists():
        try:
            history = json.loads(HISTORY_FILE.read_text())
        except Exception:
            history = []

    entry = f"{artist} - {current_title}" if artist else current_title
    if entry and (not history or history[0] != entry):
        history = [x for x in history if x != entry]
        history.insert(0, entry)
        history = history[:limit]
        HISTORY_FILE.write_text(json.dumps(history, ensure_ascii=False))

    mpc_cur = clean_line(run(["mpc", "current"]))
    raw_list = run(["mpc", "playlist"])
    if raw_list and mpc_cur and current_title and (current_title in mpc_cur):
        tracks = [clean_line(x) for x in raw_list.splitlines() if x.strip()]
        start_idx = 0
        if len(tracks) > limit:
            cur_idx = next((i for i, t in enumerate(tracks) if t == mpc_cur or current_title in t), 0)
            start_idx = max(0, min(cur_idx - 2, len(tracks) - limit))

        window = tracks[start_idx:start_idx + limit]
        lines = [span("Queue (MPD):", colors["outline_variant"])]
        for i in range(limit):
            if i < len(window):
                track_name = window[i]
                real_num = start_idx + i + 1
                is_playing = (track_name == mpc_cur) or (current_title in track_name)
                prefix = f"▶ {real_num:02d}. " if is_playing else f"  {real_num:02d}. "
                text_body = fit_text_width(track_name, total_cols - len(prefix))
                lines.append(span(prefix + text_body, colors["primary"] if is_playing else colors["outline"]))
            else:
                lines.append(span(f"  {i + 1:02d}. ---", colors["outline_variant"]))
        return lines

    lines = [span("Recent Tracks:", colors["outline_variant"])]
    for i in range(limit):
        if i < len(history):
            is_playing = (i == 0)
            prefix = f"▶ {i + 1:02d}. " if is_playing else f"  {i + 1:02d}. "
            text_body = fit_text_width(history[i], total_cols - len(prefix))
            lines.append(span(prefix + text_body, colors["primary"] if is_playing else colors["outline"]))
        else:
            lines.append(span(f"  {i + 1:02d}. ---", colors["outline_variant"]))
    return lines

def _http_get_json(url, headers=None, data=None):
    req_headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers)
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        raw = resp.read().decode("utf-8", errors="ignore").strip()
        # 兼容酷我等接口返回单引号 JSON 的情况
        if raw.startswith("{") and "'" in raw and '"' not in raw[:50]:
            raw = raw.replace("'", '"')
        return json.loads(raw)


def _clean_search_keyword(title, artist):
    """清洗歌名中的常见干扰后缀（如 (Live), [feat. xxx]）。"""
    t = re.sub(r"[\(\[（【].*?[\)\]）】]", "", title or "").strip()
    t = re.sub(r"\s+-\s+(Single|EP|Remaster.*|Live.*)$", "", t, flags=re.IGNORECASE).strip()
    a = re.sub(r"[\(\[（【].*?[\)\]）】]", "", artist or "").strip()
    a = re.split(r"[,/&、]", a)[0].strip()
    return f"{t or title} {a}".strip()


def _normalize_text(text):
    """统一转小写、去空格及常见标点，用于严格比对歌名和歌手。"""
    if not text:
        return ""
    text = re.sub(r"[(\[（【].*?[)\]）】]", "", text.lower())
    return re.sub(r"[\s\-_·.,，。'\"!！?？&/\\]+", "", text)


def _is_strict_match(target_title, target_artist, cand_title, cand_artists):
    """严格校验候选歌曲是否与目标歌名、歌手匹配（兼容字符串或列表）。"""
    t_title = _normalize_text(target_title)
    c_title = _normalize_text(cand_title)
    if not t_title or not c_title:
        return False
    if t_title != c_title and t_title not in c_title and c_title not in t_title:
        return False

    t_artist = _normalize_text(target_artist)
    if t_artist and cand_artists:
        if isinstance(cand_artists, str):
            cand_artists = [cand_artists]
        c_artists_norm = [_normalize_text(a) for a in cand_artists if a]
        if c_artists_norm and not any(t_artist in ca or ca in t_artist for ca in c_artists_norm):
            return False
    return True

def _fetch_netease_lrc(title, artist):
    keyword = _clean_search_keyword(title, artist)
    if not keyword:
        return ""
    try:
        host = "https://music." + "163.com"
        headers = {
            "Referer": host + "/",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Content-Type": "application/x-www-form-urlencoded",
            "Cookie": "os=pc; appver=2.9.7",
            "X-Real-IP": "118.88.88.88",
        }
        post_data = f"s={quote(keyword)}&type=1&offset=0&total=true&limit=5".encode("utf-8")
        req = urllib.request.Request(
            f"{host}/api/cloudsearch/pc",
            data=post_data,
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))

        for song in data.get("result", {}).get("songs", []):
            artists_list = song.get("ar") or song.get("artists") or []
            s_artists = [a.get("name", "") for a in artists_list]
            if _is_strict_match(title, artist, song.get("name", ""), s_artists):
                lrc_data = _http_get_json(
                    f"{host}/api/song/lyric?id={song['id']}&lv=1&kv=1&tv=-1&os=pc",
                    headers=headers,
                )
                lrc = lrc_data.get("lrc", {}).get("lyric", "")
                if lrc and "[" in lrc:
                    return lrc
    except Exception:
        pass
    return ""

def _fetch_qq_lrc(title, artist):
    keyword = _clean_search_keyword(title, artist)
    if not keyword:
        return ""
    try:
        headers = {
            "Referer": "https://qq.com",
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
            "Content-Type": "application/json;charset=utf-8",
        }
        payload = {
            "comm": {"ct": 24, "cv": 0},
            "req": {
                "module": "music.search.SearchCgiService",
                "method": "DoSearchForQQMusicDesktop",
                "param": {
                    "query": keyword,
                    "num_per_page": 5,
                    "page_num": 1,
                    "search_type": 0,
                },
            },
        }
        req = urllib.request.Request(
            "https://qq.com",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))

        songs = (
            data.get("req", {})
            .get("data", {})
            .get("body", {})
            .get("song", {})
            .get("list", [])
        )
        for song in songs:
            s_artists = [a.get("name", "") for a in song.get("singer", [])]
            songmid = song.get("mid") or song.get("songmid", "")
            songname = song.get("name") or song.get("songname", "")
            if songmid and _is_strict_match(title, artist, songname, s_artists):
                lrc_data = _http_get_json(
                    f"https://qq.com{songmid}&format=json&nobase64=1",
                    headers={"Referer": "https://qq.com"},
                )
                lrc = lrc_data.get("lyric", "")
                if lrc and "[" in lrc:
                    return lrc
    except Exception:
        pass
    return ""

def _fetch_kuwo_lrc(title, artist):
    keyword = _clean_search_keyword(title, artist)
    if not keyword:
        return ""
    try:
        search_host = "http://search." + "kuwo.cn"
        data = _http_get_json(
            f"{search_host}/r.s?all={quote(keyword)}&ft=music&itemset=web_2013&client=kt&pn=0&rn=5&rformat=json&encoding=utf8"
        )
        for song in data.get("abslist", []):
            rid = song.get("MUSICRID", "").replace("MUSIC_", "")
            if rid and _is_strict_match(title, artist, song.get("SONGNAME", ""), [song.get("ARTIST", "")]):
                lrc_host = "http://m." + "kuwo.cn"
                lrc_data = _http_get_json(f"{lrc_host}/newh5/singles/songinfoandlrc?musicId={rid}")
                lrclist = lrc_data.get("data", {}).get("lrclist", [])
                if lrclist:
                    return "\n".join(
                        f"[{int(float(i['time']) // 60):02d}:{float(i['time']) % 60:05.2f}]{i.get('lineLyric', '')}"
                        for i in lrclist
                    )
    except Exception:
        pass
    return ""


def _fetch_lrclib_lrc(title, artist):
    keyword = _clean_search_keyword(title, artist)
    if not keyword:
        return ""
    try:
        host = "https://" + "lrclib.net"
        songs = _http_get_json(f"{host}/api/search?q={quote(keyword)}")
        for song in songs:
            lrc = song.get("syncedLyrics", "")
            if lrc and _is_strict_match(title, artist, song.get("trackName", ""), [song.get("artistName", "")]):
                return lrc
    except Exception:
        pass
    return ""


def strip_all_timestamps(raw_lrc):
    """彻底清除所有标准时间戳 [00:00.00]、逐字时间戳 <00:00.00> 及 LRC 元标签 [ti:...]。"""
    cleaned_lines = []
    for line in raw_lrc.splitlines():
        # 跳过 [ti:歌名] [ar:歌手] [al:专辑] [by:制作] 等标签行
        if re.match(r"^\s*\[[a-zA-Z]+:.*\]\s*$", line):
            continue
        # 清除所有 [mm:ss.xx] / [mm:ss:xxx] / <mm:ss.xx> 格式的时间戳
        text = re.sub(r"[\[<]\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?[\]>]", "", line)
        text = clean_line(text)
        if text:
            cleaned_lines.append(text)
    return "\n".join(cleaned_lines)

def find_lrc_file(title, artist=""):
    """多源查找歌词：本地同名文件 -> 缓存文件 -> 网易云/QQ音乐/酷我在线自动拉取并缓存。"""
    # 1. 检查活跃播放器本地文件路径（playerctl xesam:url）
    player = get_active_player()
    p_args = ["-p", player] if player else []
    file_url = run(["playerctl", *p_args, "metadata", "xesam:url"])
    local_lrc_target = None
    if file_url.startswith("file://"):
        local_audio = Path(unquote(file_url[7:]))
        local_lrc_target = local_audio.with_suffix(".lrc")
        if local_lrc_target.exists():
            return local_lrc_target

    # 2. 检查 MPD 路径
    rel_file = run(["mpc", "-f", "%file%", "current"])
    if rel_file:
        lrc_candidate = (MUSIC_DIR / rel_file).with_suffix(".lrc")
        if lrc_candidate.exists():
            return lrc_candidate
        if not local_lrc_target and (MUSIC_DIR / rel_file).parent.exists():
            local_lrc_target = lrc_candidate

    # 3. 扫描 MUSIC_DIR 下是否已有同名 .lrc
            # 3. 本地音乐目录直接路径精确匹配（极速，不递归遍历全盘）
    if MUSIC_DIR.exists():
        safe_title = re.sub(r'[\\/*?:"<>|]', '', title).strip()
        safe_artist = re.sub(r'[\\/*?:"<>|]', '', artist).strip()
        candidates = [
            MUSIC_DIR / f"{safe_title}.lrc",
        ]
        if safe_artist:
            candidates.extend([
                MUSIC_DIR / f"{safe_artist} - {safe_title}.lrc",
                MUSIC_DIR / safe_artist / f"{safe_title}.lrc",
            ])
        for p in candidates:
            if p.exists():
                return p

    if not title:
        return None

    # 4. 检查在线歌词缓存目录（防止重复联网请求）
    LYRIC_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_key = hashlib.md5(f"{artist}-{title}".encode()).hexdigest()
    cache_lrc = LYRIC_CACHE_DIR / f"{cache_key}.lrc"
    no_lrc_flag = LYRIC_CACHE_DIR / f"{cache_key}.none"

    if cache_lrc.exists():
        return cache_lrc
    # 如果刚刚联网搜过且三家平台均无歌词，10 分钟内不再重复请求，避免卡顿
    if no_lrc_flag.exists():
        import time
        if time.time() - no_lrc_flag.stat().st_mtime < 600:
            return None

    # 5. 依次从 网易云 -> QQ音乐 -> 酷我音乐 拉取歌词
    keyword = _clean_search_keyword(title,artist)
    lrc_content = (
        _fetch_netease_lrc(title, artist)
        or _fetch_qq_lrc(title, artist)
        or _fetch_kuwo_lrc(title, artist)
        or _fetch_lrclib_lrc(title, artist)
    )

    if lrc_content and "[" in lrc_content:
        cache_lrc.write_text(lrc_content, encoding="utf-8")
        # 如果当前是本地音频文件，顺便在歌曲同目录下也保存一份永久 .lrc 文件
        if local_lrc_target and local_lrc_target.parent.exists():
            try:
                local_lrc_target.write_text(lrc_content, encoding="utf-8")
            except Exception:
                pass
        return cache_lrc

    no_lrc_flag.touch()
    return None

def parse_lrc_and_get_box(title, artist, position_sec, total_cols, colors, visible_lines=3):
    """解析 LRC 歌词并返回带方框包裹的实时滚动歌词行。"""
    inner_w = max(16, total_cols - 2)
    c_border = colors["outline_variant"]
    top_border = span("┌" + "─" * inner_w + "┐", c_border)
    bot_border = span("└" + "─" * inner_w + "┘", c_border)

    lrc_path = find_lrc_file(title,artist)
    try:
        pos = float(position_sec) if position_sec else 0.0
    except ValueError:
        pos = 0.0

    entries = []
    if lrc_path and lrc_path.exists():
        try:
            # 1. 读取并强制解码可能残留的 HTML 转义字符（如 &#58; -> :）
            content = html.unescape(lrc_path.read_text(encoding="utf-8", errors="ignore"))
            
            for line in content.splitlines():
                line = line.strip()
                if not line:
                    continue
                # 2. 跳过所有元信息标签（如 [ti:...] [ar:...] [offset:0] [kana:...]）
                if re.match(r"^\[[a-zA-Z0-9_-]+:.*\]$", line):
                    continue
                
                # 3. 提取时间戳用于进度同步
                matches = re.findall(r"\[(\d+):(\d+(?:[.:]\d+)?)\]", line)
                
                # 4. 彻底剥离所有形式的时间戳：
                # 包含 [00:12.34]、[00:12:345]、<00:12.34>、(00:12.34) 以及带空格的 [ 00:12.34 ]
                raw_text = re.sub(r"[\[<（(]\s*\d{1,3}\s*:\s*\d{1,2}(?:\s*[.:]\s*\d{1,3})?\s*[\]>）)]", "", line)
                # 清除行内可能残留的其他方括号标签
                raw_text = re.sub(r"\[[^\]]*\]", "", raw_text)
                
                lyric_text = clean_line(raw_text)
                if matches and lyric_text:
                    for m_min, m_sec in matches:
                        sec_val = float(m_sec.replace(":", "."))
                        t_sec = int(m_min) * 60 + sec_val
                        entries.append((t_sec, lyric_text))
            entries.sort(key=lambda x: x[0])
        except Exception:
            entries = []


    box_rows = [top_border]
    if not entries:
        empty_mid = ["", "♪ No Lyrics Available ♪", ""]
        for txt in empty_mid[:visible_lines]:
            centered = center_text_cols(txt, inner_w)
            box_rows.append(span("│", c_border) + span(centered, colors["outline"]) + span("│", c_border))
        box_rows.append(bot_border)
        return box_rows

    cur_idx = 0
    for i, (t_sec, _) in enumerate(entries):
        if pos >= t_sec:
            cur_idx = i
        else:
            break

    half = visible_lines // 2
    for offset_line in range(-half, half + 1):
        idx = cur_idx + offset_line
        if 0 <= idx < len(entries):
            txt = entries[idx][1]
            centered = center_text_cols(txt, inner_w)
            txt_color = colors["primary"] if offset_line == 0 else colors["outline"]
        else:
            centered = " " * inner_w
            txt_color = colors["outline"]
        box_rows.append(span("│", c_border) + span(centered, txt_color) + span("│", c_border))

    box_rows.append(bot_border)
    return box_rows


def fmt_duration(us_str):
    if not us_str:
        return "00:00"
    try:
        seconds = int(us_str) // 1_000_000
    except ValueError:
        return "00:00"
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def progress_bar(position_sec, duration_us, width, colors):
    """返回 (markup, ratio)。填充用 primary，空槽用 outline_variant。"""
    empty = span("░" * width, colors["outline_variant"])
    if not position_sec or not duration_us:
        return empty, 0.0
    try:
        pos = float(position_sec)
        total = int(duration_us) / 1_000_000
        if total <= 0:
            raise ValueError
        ratio = max(0.0, min(pos / total, 1.0))
    except (ValueError, ZeroDivisionError):
        return empty, 0.0
    filled = int(ratio * width)
    bar = span("▓" * filled, colors["primary"]) + span("░" * (width - filled), colors["outline_variant"])
    return bar, ratio


def album_art_ascii(art_url, size):
    """把专辑封面转成纯 ASCII 图形（1:1 正方形）；无封面时返回严格等宽的占位框。"""
    w, h = round(size * 2.22), size
    # 无封面时的固定尺寸占位框（保证右侧文字绝对不会被顶上去）
    placeholder_lines = [
        "┌" + "─" * (w - 2) + "┐",
        *["│" + " " * (w - 2) + "│" for _ in range(h // 2 - 2)],
        "│" + "NO COVER".center(w - 2) + "│",
        "│" + "♪ ♫ ♪".center(w - 2) + "│",
        *["│" + " " * (w - 2) + "│" for _ in range(h - (h // 2 + 2))],
        "└" + "─" * (w - 2) + "┘",
    ]
    placeholder = "\n".join(placeholder_lines[:h])

    if not art_url:
        return placeholder

    ART_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ascii_cache = ART_CACHE_DIR / f"{hashlib.md5(f'{art_url}_{w}x{h}'.encode()).hexdigest()}.ascii"

    # 1. 如果已经转换过，直接读缓存，保证封面完全定格、零延迟
    if ascii_cache.exists():
        cached = ascii_cache.read_text()
        if cached.strip():
            return cached

    # 2. 获取原图
    if art_url.startswith("file://"):
        img_path = Path(art_url[7:])
    else:
        img_path = ART_CACHE_DIR / hashlib.md5(art_url.encode()).hexdigest()
        if not img_path.exists():
            subprocess.run(["curl", "-sL", "-o", str(img_path), art_url], stderr=subprocess.DEVNULL)

    if not img_path.exists():
        return placeholder

    # 3. 调用 chafa 生成 1:1 纯 ASCII 字符画
    try:
        out = subprocess.check_output(
            [
                "chafa",
                "--format", "symbols",
                "--symbols", "block",
                "--colors", "none",
                "--bg", "#1e1e2e",   # 防止透明背景 PNG 变全空导致塌陷
                "--size", f"{w}x{h}",
                "--stretch",
                str(img_path),
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        ).rstrip("\n")

        if not out.strip():
            return placeholder

        # 确保每一行都严格补齐到 w 列宽度，防止右侧参差不齐
        fixed_lines = [line.ljust(w)[:w] for line in out.splitlines()]
        result = "\n".join(fixed_lines)
        ascii_cache.write_text(result)
        return result
    except (subprocess.CalledProcessError, FileNotFoundError):
        return placeholder

def colorize_ascii_line(line, colors):
    """把 chafa --colors none 输出的单行 ASCII 按字符密度映射为 Matugen 多色（合并相邻同色标签）。"""
    def get_color(ch):
        if ch == " ":
            return None
        if ch in ".,:-~":
            return colors["outline"]            # 暗部：轮廓灰
        if ch in "=+*!?":
            return colors["secondary"]          # 中间调：次要色
        if ch in "#$%&":
            return colors["tertiary"]           # 亮部：第三色
        return colors["primary"]                # 高光：主强调色（含 @、W、M 等最密字符及占位框线）

    out = []
    cur_color = None
    buf = []

    for ch in line:
        c = get_color(ch)
        if c == cur_color:
            buf.append(ch)
        else:
            if buf:
                chunk = "".join(buf)
                out.append(chunk if cur_color is None else span(chunk, cur_color))
            cur_color = c
            buf = [ch]

    if buf:
        chunk = "".join(buf)
        out.append(chunk if cur_color is None else span(chunk, cur_color))

    return "".join(out)

def cava_wave(bars, colors, is_playing=True):
  blocks = "▂▃▄▅▆▇██"
  palette = [colors["primary"], colors["tertiary"], colors["secondary"]]

  # 暂停时显示静态低平波纹
  if not is_playing:
    return "".join(
        f'<span foreground="{palette[i % len(palette)]}">⣀</span>'
        for i in range(bars)
    )

  # 用多组正弦波叠加计算实时高度，确保每次刷新都有自然的起伏变化
  t = time.time() * 4.0
  out = []
  for i in range(bars):
    # 结合位置 i 和时间 t 生成连续流动的波浪
    wave = (math.sin(i * 0.8 + t) + math.sin(i * 0.4 - t * 0.7) + 2.0) / 4.0
    idx = int(wave * (len(blocks) - 1))
    ch = blocks[max(0, min(idx, len(blocks) - 1))]
    out.append(f'<span foreground="{palette[i % len(palette)]}">{ch}</span>')
  return "".join(out)

def _wrap_by_cols(text, max_cols, max_lines=20):
    """按精确终端列宽折行：使用 char_width 测宽，并保护完整英文单词不被劈开"""
    if not text:
        return []
    text = re.sub(r"\s+", " ", text).strip()
    tokens = re.findall(r"[A-Za-z0-9_.'-]+|\s+|.", text)
    lines, cur_line, cur_cols = [], [], 0

    for tok in tokens:
        if not cur_line and tok.isspace():
            continue
        tw = str_width(tok)

        # 单个超长词超过整行时，按字符安全切分
        if tw > max_cols:
            for ch in tok:
                cw = char_width(ch)
                if cur_cols + cw > max_cols:
                    lines.append("".join(cur_line).rstrip())
                    if len(lines) >= max_lines:
                        lines[-1] = lines[-1][:-1] + "…"
                        return lines
                    cur_line, cur_cols = [ch], cw
                else:
                    cur_line.append(ch)
                    cur_cols += cw
            continue

        if cur_cols + tw > max_cols:
            lines.append("".join(cur_line).rstrip())
            if len(lines) >= max_lines:
                lines[-1] = lines[-1][:-1] + "…"
                return lines
            if tok.isspace():
                cur_line, cur_cols = [], 0
            else:
                cur_line, cur_cols = [tok], tw
        else:
            cur_line.append(tok)
            cur_cols += tw

    if cur_line:
        lines.append("".join(cur_line).rstrip())
    return lines[:max_lines]

def _fetch_baike_desc(keyword):
  """国内直连百度百科 OpenAPI 获取歌手或专辑简介（免代理、无风控）"""
  if not keyword:
    return ""
  try:
    host = "https://baike." + "baidu.com"
    url = f"{host}/api/openapi/BaikeLemmaCardApi?scope=103&format=json&appid=379020&bk_key={urllib.parse.quote(keyword)}&bk_length=150"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=3) as resp:
      data = json.loads(resp.read().decode("utf-8"))
      return data.get("abstract", "").strip()
  except Exception:
    return ""

def _fetch_netease_meta_raw(artist, album):
  """结合网易云（发行时间/厂牌）与百度百科（歌手/专辑简介），国内直连且缓存有效结果"""
  clean_artist = re.sub(r"[\(\[（【].*?[\)\]）】]", "", artist or "").strip()
  clean_artist = re.split(r"[,/&、]", clean_artist)[0].strip()
  clean_album = re.sub(r"[\(\[（【].*?[\)\]）】]", "", album or "").strip()

  cache_key = hashlib.md5(
      f"{clean_artist}|{clean_album}".encode("utf-8")
  ).hexdigest()
  cache_file = os.path.join(META_CACHE_DIR, f"{cache_key}.json")
  if os.path.exists(cache_file):
    try:
      with open(cache_file, "r", encoding="utf-8") as f:
        cached = json.load(f)
        # 只有缓存里确实有内容时才直接返回，避免死锁空缓存
        if (
            cached.get("artist_desc")
            or cached.get("album_tag")
            or cached.get("album_desc")
        ):
          return cached
    except Exception:
      pass

  host = "https://music." + "163.com"
  headers = {"User-Agent": "Mozilla/5.0", "Referer": host + "/"}
  res = {
      "artist": clean_artist,
      "artist_desc": "",
      "album": clean_album,
      "album_tag": "",
      "album_desc": "",
  }

  # 1. 查歌手简介（百度百科秒出歌手介绍，网易云补充作品数）
  if clean_artist:
    res["artist_desc"] = _fetch_baike_desc(clean_artist)
    if not res["artist_desc"]:
      try:
        s_url = f"{host}/api/search/get/web?s={urllib.parse.quote(clean_artist)}&type=100&limit=1"
        with urllib.request.urlopen(
            urllib.request.Request(s_url, headers=headers), timeout=3
        ) as resp:
          artists = (
              json.loads(resp.read().decode("utf-8"))
              .get("result", {})
              .get("artists", [])
          )
        if artists:
          a = artists[0]
          alias = f" ({'/'.join(a['alias'])})" if a.get("alias") else ""
          res["artist_desc"] = (
              f"{a.get('name', clean_artist)}{alias} · 收录专辑"
              f" {a.get('albumSize', 0)} 张 / 单曲 {a.get('musicSize', 0)} 首"
          )
      except Exception:
        pass

  # 2. 查专辑发行标签（网易云 type=10 直接返回日期和厂牌，无需调详情接口）+ 百度百科简介
  if clean_album:
    try:
      kw = f"{clean_album} {clean_artist}".strip()
      a_url = f"{host}/api/search/get/web?s={urllib.parse.quote(kw)}&type=10&limit=1"
      with urllib.request.urlopen(
          urllib.request.Request(a_url, headers=headers), timeout=3
      ) as resp:
        albums = (
            json.loads(resp.read().decode("utf-8"))
            .get("result", {})
            .get("albums", [])
        )
      if albums:
        al = albums[0]
        pub_ts = al.get("publishTime", 0)
        pub_date = (
            time.strftime("%Y-%m-%d", time.localtime(pub_ts / 1000))
            if pub_ts
            else ""
        )
        company = (al.get("company") or "").strip()
        sub_type = (al.get("subType") or "").strip()
        tags = [t for t in (pub_date, company, sub_type) if t]
        res["album_tag"] = " · ".join(tags)
    except Exception:
      pass

    # 补充专辑百科简介（如 《ルミナス》 或 《最伟大的作品》）
    res["album_desc"] = _fetch_baike_desc(clean_album)

  # 仅当抓到有效内容时写入缓存
  if res["artist_desc"] or res["album_tag"] or res["album_desc"]:
    with open(cache_file, "w", encoding="utf-8") as f:
      json.dump(res, f, ensure_ascii=False)

  return res

def get_meta_tooltip_lines(artist, album, total_cols, colors):
    """生成带 Matugen 配色和严格列宽限制的歌手/专辑卡片行"""
    meta = _fetch_netease_meta_raw(artist, album)
    lines = [span("─" * total_cols, colors["outline_variant"])]
    # 扣除左侧 "  " 2列缩进 + 2列安全缓冲，保证总宽度严格小于分割线
    inner_cols = max(20, total_cols - 3)

    # 歌手区块
    if meta["artist"]:
        artist_header = fit_text_width(f"   Artist · {meta['artist']}", total_cols - 2)
        lines.append(span(artist_header, colors["tertiary"]))
        if meta["artist_desc"]:
            for wline in _wrap_by_cols(meta["artist_desc"], inner_cols, max_lines=15):
                lines.append(span(f"  {wline}", colors["on_surface_variant"]))
        else:
            lines.append(span("  暂无歌手简介", colors["outline"]))

    # 专辑区块
    if meta["album"]:
        if meta["artist"]:
            lines.append('<span font_size="3pt"> </span>')
        album_header = fit_text_width(f"   Album  · 《{meta['album']}》", total_cols - 2)
        lines.append(span(album_header, colors["secondary"]))
        if meta["album_tag"]:
            for tline in _wrap_by_cols(meta["album_tag"], inner_cols, max_lines=1):
                lines.append(span(f"  [{tline}]", colors["primary"]))
        if meta["album_desc"]:
            for dline in _wrap_by_cols(meta["album_desc"], inner_cols, max_lines=4):
                lines.append(span(f"  {dline}", colors["on_surface_variant"]))
        elif not meta["album_tag"]:
            lines.append(span("  暂无专辑详情", colors["outline"]))

    return lines

def main():
    colors = load_colors()
    status, artist, title, album, art_url, duration_us, position_sec = get_status()

    # ---------- 无播放 ----------
    if status not in ("Playing", "Paused") or not title:
        print(json.dumps({
            "text": span("[■] 无音乐播放", colors["outline"]),
            "tooltip": span("无音乐播放", colors["on_surface"]),
            "class": "stopped",
        }))
        return

    # ---------- 1. 状态图标（固定不滚动）----------
    icon = "▶" if status == "Playing" else "⏸"
    icon_color = colors["primary"] if status == "Playing" else colors["tertiary"]
    status_icon = f'<span foreground="{icon_color}">[{icon}]</span>'

    # ---------- 2. 更新全局滚动偏移量 & Bar 文本 ----------
    offset = 0
    if STATE_FILE.exists():
        try:
            offset = json.loads(STATE_FILE.read_text()).get("offset", 0)
        except Exception:
            offset = 0
    offset += SCROLL_STEP
    STATE_FILE.write_text(json.dumps({"offset": offset}))

    scroll_text = f"{album} - {artist} - {title}"
    display_plain = get_marquee_text(scroll_text, MAX_LENGTH, offset)
    display_markup = span(display_plain, colors["on_surface"])
    bar_text = f"{status_icon} {display_markup}"

    # ---------- 3. Tooltip ----------
    art = album_art_ascii(art_url, ART_SIZE)
    dur = fmt_duration(duration_us)
    wave = cava_wave(CAVA_BARS, colors, is_playing=(status == "Playing"))

    # 进度条依然用完整宽度撑住弹窗总宽（例如 TOOLTIP_WIDTH = 38 时，进度条宽 32）
    bar_width = max(10, TOOLTIP_WIDTH - 9)
    prog_markup, ratio = progress_bar(position_sec, duration_us, bar_width, colors)

    # 关键：文字截断宽度比总宽少 4 列，留出安全缓冲，绝对不会触发 GTK 自动折行！
    safe_text_cols = max(12, TOOLTIP_WIDTH - 4)
    tt_title = get_marquee_text(title, safe_text_cols, offset)
    tt_artist = get_marquee_text(artist, safe_text_cols, offset)
    tt_album = get_marquee_text(album, safe_text_cols, offset)
    next_track_raw = get_next_track()
    tt_next = get_marquee_text(next_track_raw, safe_text_cols, offset)

   # 右栏：播放信息，标签用 outline，值用主题色
    right_lines = [
        f'{span("Song     : ", colors["outline_variant"])}{span(tt_title, colors["primary"])}',
        f'{span("Artist   : ", colors["outline_variant"])}{span(tt_artist, colors["tertiary"])}',
        f'{span("Album    : ", colors["outline_variant"])}{span(tt_album, colors["secondary"])}',
        f'{span("Duration : ", colors["outline_variant"])}{span(dur, colors["on_surface_variant"])}',
        f'{span("Progress : ", colors["outline_variant"])}{prog_markup} {span(f"{int(ratio * 100)}%", colors["on_surface_variant"])}',
        f'{span("Wave     : ", colors["outline_variant"])}{wave}',
        f'{span("Next     : ", colors["outline_variant"])}{span(tt_next, colors["outline"])}',
    ]

    # 左栏：专辑 ASCII，用 on_surface_variant 染色
    if art:
        art_lines = art.split("\n")
        left_colored = [colorize_ascii_line(line, colors) for line in art_lines]
    else:
        left_colored = [""]

    max_lines = max(len(left_colored), len(right_lines))
    left_colored += [""] * (max_lines - len(left_colored))
    right_lines += [""] * (max_lines - len(right_lines))

    total_tooltip_cols = (ART_SIZE * 2) + 3 + 11 + TOOLTIP_WIDTH
    gap = '<span font_size="4pt"> </span>'  # 精致半行上下留白

    tooltip_lines = [gap]
    tooltip_lines.extend(f"{lc}   {r}" for lc, r in zip(left_colored, right_lines))
    tooltip_lines.append(gap)
    tooltip_lines.append(span("─" * total_tooltip_cols, colors["outline_variant"]))
    tooltip_lines.extend(get_playlist_lines(title, artist, total_tooltip_cols, colors, limit=PLAYLIST_ITEMS))
    tooltip_lines.append(gap)
    tooltip_lines.extend(parse_lrc_and_get_box(title, artist, position_sec, total_tooltip_cols, colors, visible_lines=LYRIC_LINES))
    tooltip_lines.append(gap)
    tooltip_lines.extend(get_meta_tooltip_lines(artist, album, total_tooltip_cols, colors))
    tooltip_lines.append(gap)
    tooltip_lines.append(span("─" * total_tooltip_cols, colors["outline_variant"]))
    footer_text = center_text_cols("LMB:rmpc - playerctl", total_tooltip_cols)
    tooltip_lines.append(span(footer_text, colors["outline"]))
    tooltip_lines.append(gap)

    raw_tooltip = "\n".join(tooltip_lines)
    tooltip = f'<span font_desc="{FONT_FAMILY} {TOOLTIP_FONT_SIZE}">{raw_tooltip}</span>'

    print(json.dumps({
        "text": bar_text,
        "tooltip": tooltip,
        "class": status.lower(),
    }))


if __name__ == "__main__":
    main()

