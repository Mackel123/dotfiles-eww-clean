#!/usr/bin/env python3
import calendar
from datetime import datetime
import json
import os
import re
import sys
import time
from zoneinfo import ZoneInfo
import urllib.request
import xml.etree.ElementTree as ET
import subprocess
#from email.utils import parsedate_to_datetime
#import html

COLORS_CSS = os.path.expanduser("~/.config/niri/waybar/colors.css")
TODO_FILE = os.path.expanduser("~/.config/niri/waybar/todo.md")
STATE_FILE = os.path.expanduser("~/.cache/waybar_clock_state.json")
TZ = ZoneInfo("Asia/Shanghai")
EVENT_CACHE_FILE = os.path.expanduser("~/.cache/waybar_event_cache.json")

def get_ip_location(opener=None):
    """Return public-IP latitude/longitude without storing a street address."""
    try:
        if opener is None:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        data = json.loads(opener.open("https://ipinfo.io/json", timeout=8).read().decode("utf-8"))
        lat, lon = (float(x) for x in str(data.get("loc", "")).split(","))
        return lat, lon
    except Exception:
        return None

def load_state():
    default = {"alt": False, "mode": "year", "year_offset": 0}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r") as f:
                default.update(json.load(f))
        except Exception:
            pass
    return default

def save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)

def get_matugen_colors():
    """直接从 ~/.config/niri/waybar/colors.css 动态读取所需颜色"""
    colors = {}
    if os.path.exists(COLORS_CSS):
        with open(COLORS_CSS, "r", encoding="utf-8") as f:
            content = f.read()
        for key in (
            "primary", "on_primary", "inverse_primary",
            "on_background", "on_surface_variant", "outline",
            "on_surface","secondary", "on_secondary", "on_tertiary"
        ):
            m = re.search(rf"@define-color\s+{key}\s+(#[0-9a-fA-F]{{6,8}});", content)
            if m:
                colors[key] = m.group(1)
    return colors

def span(text, fg=None, bg=None, bold=False, underline=False, size=None, font=None):
    attrs = []
    if fg: attrs.append(f"foreground='{fg}'")
    if bg: attrs.append(f"background='{bg}'")
    if bold: attrs.append("font_weight='bold'")
    if underline: attrs.append("underline='single'")
    if size: attrs.append(f"size='{size}'")
    if font: attrs.append(f"font_family='{font}'")
    return f"<span {' '.join(attrs)}>{text}</span>" if attrs else text

def truncate_display_width(text, max_width):
    """按终端/等宽显示宽度截断（中文算2格，英文算1格），防止撑破日历框"""
    width = 0
    result = []
    for ch in text:
        w = 2 if ord(ch) > 127 else 1
        if width + w > max_width - 3:
            return "".join(result) + "..."
        result.append(ch)
        width += w
    return text

def escape_pango(text):
    # 剔除会导致 Pango/XML 解析失败的不可见控制字符
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text))
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )

#def to_pure_ascii(text):
#    cleaned = "".join(ch if 32 <= ord(ch) <= 126 else "_" for ch in text)
#    return re.sub(r"_+", "_", cleaned).strip("_")

def render_month_block(year, month, now, colors):
    """生成单个月份的 8 行等宽文本块（含右侧周数 Wxx），每行固定 26 列"""
    c_pri = colors.get("primary")
    c_on_pri = colors.get("on_primary")
    c_out = colors.get("outline")
    c_txt = colors.get("on_surface")

    cal = calendar.Calendar(firstweekday=0)
    weeks = cal.monthdatescalendar(year, month)

    title = calendar.month_name[month]
    lines = [
        span(f"{title:<26}", fg=c_pri, bold=True),
        span("Mo Tu We Th Fr Sa Su     ", fg=c_out, bold=True)  # 20 + 5 = 25 字符
    ]

    for wk in weeks:
        row = []
        for d in wk:
            if d.month != month:
                row.append("   ")
            elif d.year == now.year and d.month == now.month and d.day == now.day:
                row.append(span(f"{d.day:2d}", fg=c_on_pri, bg=c_pri, bold=True, underline=True) + " ")
            else:
                row.append(f"{d.day:2d} ")
        iso_wk = wk[0].isocalendar()[1]
        # 原本是 " " + Wxx（共4格），改成 "  " + Wxx（共5格），与星期行对齐
        row.append("  " + span(f"W{iso_wk:02d}", fg=c_out, bold=True))
        lines.append("".join(row))

    while len(lines) < 8:
        lines.append(" " * 26)
    return lines

def build_boxed_calendar(now, state, colors):
    """生成带连续细线外框的日历"""
    c_border = colors.get("outline")
    c_pri = colors.get("primary")
    c_on_pri = colors.get("on_primary")
    target_year = now.year + state.get("year_offset", 0)
    if state.get("mode") == "month":
        inner_w = 28
        badge = span(f"  {calendar.month_name[now.month]} {target_year} ", fg=c_on_pri, bg=c_pri, bold=True, size="x-large")
        month_lines = render_month_block(target_year, now.month, now, colors)
        rows = [
            badge,
            span(f"┌{'─' * inner_w}┐", fg=c_border)
        ]
        for line in month_lines:
            rows.append(f"│ {line} │")
        rows.append(span(f"└{'─' * inner_w}┘", fg=c_border))
        return rows, inner_w + 2
  # 全年 3 列 x 4 行布局：3*26 + 2*3 = 84 列，左右各留 1 格内边距 -> inner_w = 86
    inner_w = 86
    badge = span(f"  Calendar {target_year} ", fg=c_on_pri, bg=c_pri, bold=True,size="x-large")
    rows = [
        badge,
        span(f"┌{'─' * inner_w}┐", c_border)
    ]

    for row_idx in range(4):
        blocks = [render_month_block(target_year, row_idx * 3 + c + 1, now, colors) for c in range(3)]
        for line_i in range(8):
            combined = "   ".join(b[line_i] for b in blocks)
            rows.append(f"│ {combined} │")
#        if row_idx < 3:
#            rows.append(f"│{' ' * inner_w}│")
  
    rows.append(span(f"└{'─' * inner_w}┘", c_border))
    return rows, inner_w + 2

def render_markdown_pango(text, fg=None, bold=False):
    """将常见 Markdown 语法转换为 Pango Markup（完整保留行首缩进）"""
    # 捕获并保留行首缩进空格，不再吞掉缩进
    text = re.sub(r"^(\s*)-\s*\[\s*\]\s*", r"\1☐ ", text)
    text = re.sub(r"^(\s*)-\s*\[[xX]\]\s*", r"\1☑ ", text)
    text = re.sub(r"^(\s*)[-*]\s+", r"\1• ", text)

    escaped = escape_pango(text)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"\*(.+?)\*", r"<i>\1</i>", escaped)
    escaped = re.sub(r"~~(.+?)~~", r"<s>\1</s>", escaped)
    escaped = re.sub(r"`(.+?)`", r"<tt>\1</tt>", escaped)

    return span(escaped, fg=fg, bold=bold)

def build_todo_section(colors, max_width):
    """读取 ~/Documents/todo.md 并格式化 Todo List（支持缩进、注释与局部加粗）"""
    c_pri = colors.get("primary")
    c_on_pri = colors.get("on_primary")
    c_on_sec = colors.get("on_secondary")
    c_dim = colors.get("on_surface_variant")
    c_txt = colors.get("on_surface")

    lines = [
        span("  Todo List ", fg=c_on_pri, bg=c_pri, bold=True, size="large"),
        ""
    ]

    if not os.path.exists(TODO_FILE):
        lines.append(span(f"  Todo file not found: {TODO_FILE}", fg=c_dim, size="large"))
        return lines

    with open(TODO_FILE, "r", encoding="utf-8") as f:
        # 过滤空行以及 HTML 隐藏注释行（<!-- ... -->）
        raw_lines = [
            line.rstrip("\r\n").replace("\t", "  ")
            for line in f
            if line.strip() and not line.strip().startswith("<!--")
        ]

    if not raw_lines:
        lines.append(span("  No pending tasks.", fg=c_dim, size="large"))
        return lines

    todo_font = "LXGW WenKai, Noto Sans CJK SC, JetBrainsMono NF, sans-serif"

    displayed_count = 0
    has_more = False
    skip_sub_notes = False

    for raw in raw_lines:
        is_done = bool(re.match(r"^\s*-\s*\[[xX]\]", raw))
        is_sub_note = bool(re.match(r"^\s+[^-*☐☑•]", raw))

        if is_done:
            # 新增：已完成代办直接隐藏，并跳过它下方的缩进备注
            skip_sub_notes = True
            continue

        if is_sub_note:
            if skip_sub_notes:
                continue
            clean = truncate_display_width(raw, max_width - 2)
            row_content = render_markdown_pango(clean, fg=c_dim, bold=False)
            lines.append(span(f"  {row_content}", font=todo_font, size="large"))
        else:
            # 新增：限制显示的未完成代办数量为 10
            if displayed_count >= 10:
                has_more = True
                skip_sub_notes = True
                continue
            
            displayed_count += 1
            skip_sub_notes = False

            clean = truncate_display_width(raw, max_width - 2)
            parts = re.split(r"(\[\d{4}-\d{2}-\d{2}\])", clean)
            rendered_parts = []
            for p in parts:
                if re.match(r"^\[\d{4}-\d{2}-\d{2}\]$", p):
                    rendered_parts.append(span(escape_pango(p), fg=c_on_pri, bg=c_pri, bold=True) + " ")
                elif p:
                    rendered_parts.append(render_markdown_pango(p, fg=c_txt, bold=False))
            row_content = "".join(rendered_parts)
            lines.append(span(f"  {row_content}", font=todo_font, size="large"))

    if has_more:
        # 新增：超出 10 条时的截断提示
        lines.append(span("  ... Open todo.md to see more", fg=c_dim, size="large"))
    elif displayed_count == 0:
        # 新增：如果全都打勾完成被隐藏了，显示“暂无待办事项”
        return [
            span("  Todo List ", fg=c_on_pri, bg=c_pri, bold=True, size="large"),
            span("  No pending tasks", fg=c_dim, size="large")
        ]

    return lines

def fetch_event_data_background():
    """后台强制直连抓取天气+空气质量及权威即时新闻并写入缓存"""
    data = {"weather": "Weather  Loading...", "news": [], "ts": time.time()}
    if os.path.exists(EVENT_CACHE_FILE):
        try:
            with open(EVENT_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            pass

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    opener.addheaders = [("User-Agent", "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36")]

    # 1. 获取天气与空气质量（分片拼接完整 API 域名与路径）
    try:
        _loc = get_ip_location(opener)
        lat, lon = _loc if _loc else (0.0, 0.0)
        city_label = os.environ.get("WAYBAR_WEATHER_CITY", "Weather")

        w_host = "".join(["https://", "api.", "open-meteo.", "com/v1/forecast"])
        a_host = "".join(["https://", "air-quality-api.", "open-meteo.", "com/v1/air-quality"])

        w_url = f"{w_host}?latitude={lat}&longitude={lon}&current=temperature_2m,weather_code&timezone=Asia%2FShanghai"
        a_url = f"{a_host}?latitude={lat}&longitude={lon}&current=us_aqi&timezone=Asia%2FShanghai"

        w_json = json.loads(opener.open(w_url, timeout=8).read().decode("utf-8"))["current"]
        a_json = json.loads(opener.open(a_url, timeout=8).read().decode("utf-8"))["current"]

        wmo_map = {
            0: "Clear", 1: "Mainly Clear", 2: "Partly Cloudy", 3: "Overcast",
            45: "Fog", 48: "Rime Fog", 51: "Light Drizzle", 61: "Light Rain",
            63: "Moderate Rain", 65: "Heavy Rain", 80: "Rain Showers", 95: "Thunderstorm"
        }
        desc = wmo_map.get(w_json.get("weather_code", 0), "Cloudy")
        temp = w_json.get("temperature_2m", "--")
        aqi = a_json.get("us_aqi", "--")
        aqi_level = "Good" if isinstance(aqi, (int, float)) and aqi <= 50 else ("Moderate" if isinstance(aqi, (int, float)) and aqi <= 100 else "Unhealthy")

        data["weather"] = f"{city_label}  {desc} {temp}°C  |  AQI {aqi} ({aqi_level})"
    except Exception as e:
        print(f"[Weather Error] {e}", file=sys.stderr)

    # 2. 获取国内权威即时新闻 RSS（分片拼接完整 XML 路径）
    from email.utils import parsedate_to_datetime
    import html

    rss_sources = [
        {"name": "早报", "url": "".join(["https://", "feed.quanwenrss.", "com/feed/zaobao-latest-china.xml"])},
        {"name": "少数派", "url": "".join(["https://", "sspai.", "com/feed"])},
        {"name": "阮一峰", "url": "".join(["https://", "www.ruanyifeng.", "com/blog/atom.xml"])},
    ]

    atom_ns = "".join(["{http://", "www.", "w3.org/2005/Atom}"])
    all_news = []

    for src in rss_sources:
        try:
            xml_bytes = opener.open(src["url"], timeout=8).read()
            root = ET.fromstring(xml_bytes)

            # 自动兼容 RSS 2.0 (<item>) 与 Atom (<entry>)
            entries = root.findall(".//item")
            is_atom = False
            if not entries:
                entries = root.findall(f".//{atom_ns}entry")
                is_atom = True

            for entry in entries[:3]:
                if not is_atom:
                    title = (entry.findtext("title") or "").strip()
                    pub_date = (entry.findtext("pubDate") or "").strip()
                    summary = (entry.findtext("summary") or "").strip()
                    desc = (entry.findtext("description") or "").strip()
                    raw_body = summary if len(summary) > 4 else desc
                else:
                    title = (entry.findtext(f"{atom_ns}title") or "").strip()
                    pub_date = (entry.findtext(f"{atom_ns}published") or entry.findtext(f"{atom_ns}updated") or "").strip()
                    raw_body = (entry.findtext(f"{atom_ns}content") or entry.findtext(f"{atom_ns}summary") or "").strip()

                # 时间解析并转换为本地时间
                t_str = ""
                try:
                    if "T" in pub_date and ("Z" in pub_date or "+" in pub_date):
                        dt_local = datetime.fromisoformat(pub_date.replace("Z", "+00:00")).astimezone(TZ)
                        t_str = dt_local.strftime("%m-%d")
                    else:
                        dt_local = parsedate_to_datetime(pub_date).astimezone(TZ)
                        t_str = dt_local.strftime("%H:%M")
                except Exception:
                    t_str = "最新"

                # 清洗 HTML 标签与固定开头套话
                clean_body = html.unescape(re.sub(r"<[^>]+>", " ", raw_body))
                clean_body = re.sub(r"\s+", " ", clean_body).strip()
                clean_body = re.sub(r"^（[^）]{2,12}讯）\s*", "", clean_body)
                clean_body = re.sub(r"^本文(原载于|来自微信公众号)[^，。]*[，。]\s*", "", clean_body)
                clean_body = re.sub(r"^这里记录每周值得分享的科技内容，周五发布。\s*本杂志开源[^。]*。\s*(封面图\s*)?", "", clean_body)
                clean_body = re.sub(r"查看全文\s*$", "", clean_body).strip()

                title = re.sub(r"\s+", " ", html.unescape(title)).strip()
                if title:
                    all_news.append({
                        "source": src["name"],
                        "time": t_str,
                        "title": title,
                        "summary": clean_body or "暂无详细摘要"
                    })
        except Exception as e:
            print(f"[News Error {src['name']}] {e}", file=sys.stderr)

    if all_news:
        data["news"] = all_news

    data["ts"] = time.time()
    os.makedirs(os.path.dirname(EVENT_CACHE_FILE), exist_ok=True)
    with open(EVENT_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

def get_cached_event_data():
    """读取缓存，超过30分钟自动触发后台静默更新"""
    cache = {"weather": "Weather  Loading...", "news": [], "ts": 0}
    if os.path.exists(EVENT_CACHE_FILE):
        try:
            with open(EVENT_CACHE_FILE, "r", encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            pass

    if time.time() - cache.get("ts", 0) > 3600:
        subprocess.Popen([sys.executable, __file__, "--update-cache"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return cache

def get_lunar_and_holidays(now):
    """计算农历日期及春节、最近重要节日倒计时"""
    today = now.date()
    lunar_str = ""
    try:
        from zhdate import ZhDate
        zh = ZhDate.from_datetime(datetime(today.year, today.month, today.day))
        lunar_str = zh.chinese().split(" ")[0]
    except ImportError:
        lunar_str = f"{today.year}年{today.month}月{today.day}日"

    holidays = [
        ("元旦", datetime(2027, 1, 1).date()),
        ("春节", datetime(2027, 2, 6).date()),
        ("清明节", datetime(2027, 4, 5).date()),
        ("五一劳动节", datetime(2027, 5, 1).date()),
        ("端午节", datetime(2027, 6, 9).date()),
        ("中秋节", datetime(2027, 9, 15).date()),
        ("国庆节", datetime(2027, 10, 1).date()),
    ]
    upcoming = [(name, (d - today).days) for name, d in holidays if (d - today).days >= 0]
    nearest_name, nearest_days = upcoming[0] if upcoming else ("元旦", 0)
    spring_days = next((days for name, days in upcoming if name == "春节"), 0)

    return lunar_str, nearest_name, nearest_days, spring_days

def pad_display_width(text, target_width, cjk_ratio=1.95):
    """按显示宽度在右侧补空格，确保边框垂直对齐"""
    w = sum(cjk_ratio if ord(ch) > 127 else 1 for ch in text)
    return text + (" " * max(0, target_width - w))

def wrap_text_two_lines(text, first_max_w, second_max_w):
    """按显示宽度将文本最多拆分为两行，超出部分自动加省略号"""
    line1, w1, idx = [], 0, 0
    for i, ch in enumerate(text):
        cw = 2 if ord(ch) > 127 else 1
        if w1 + cw > first_max_w:
            break
        line1.append(ch)
        w1 += cw
        idx = i + 1
    else:
        return "".join(line1), ""

    rest = text[idx:].lstrip()
    if not rest:
        return "".join(line1), ""

    line2 = truncate_display_width(rest, second_max_w)
    return "".join(line1), line2

def build_event_section(now, colors, max_width):
    """构建 Event 模块：大标题 + 农历节日倒计时 + 英文天气 + 带边框人民网新闻"""
    c_inv_pri = colors.get("inverse_primary")
    c_on_bg = colors.get("on_background")
    c_pri = colors.get("primary")
    c_on_pri = colors.get("on_primary")
    c_on_sec = colors.get("on_secondary")
    c_on_ter = colors.get("on_tertiary")
    c_border = colors.get("outline")
    c_txt = colors.get("on_surface")
    c_sub = colors.get("on_surface_variant")

    num_font = "Noto Serif, Noto Serif CJK SC, serif"
    body_font = "LXGW WenKai, Noto Sans CJK SC, JetBrainsMono NF, sans-serif"

    # 1. Event 大标题
    lines = [
        span("  Event ", fg=c_on_bg, bg=c_inv_pri, bold=True, size="x-large"),
        ""
    ]

    # 2. 第一部分：农历 + 春节与最近节日倒计时
    lunar_str, nearest_name, nearest_days, spring_days = get_lunar_and_holidays(now)
    d_nearest = span(f" {nearest_days} ", fg=c_on_pri, bg=c_pri, bold=True, font=num_font, size="large")
    d_spring = span(f" {spring_days} ", fg=c_on_pri, bg=c_pri, bold=True, font=num_font, size="large")

    holiday_line = (
        span(f"农历 {lunar_str}  |  ", fg=c_txt, font=body_font, size="large") +
        span(f"距{nearest_name} ", fg=c_sub, font=body_font, size="large") + d_nearest + span(" 天  ", fg=c_sub, font=body_font, size="large") +
        span("距春节 ", fg=c_sub, font=body_font, size="large") + d_spring + span(" 天", fg=c_sub, font=body_font, size="large")
    )
    lines.append(holiday_line)

    # 3. 第二部分：重庆-南岸区 英文天气 + 空气质量
    event_data = get_cached_event_data()
    weather_text = escape_pango(event_data.get("weather", ""))
    lines.append(span(f" {weather_text}", fg=c_txt, font="JetBrainsMono NF, monospace", size="large"))
    lines.append("")

    # 4. 第三部分：News 居中标题（使用 secondary 背景 + on_secondary 文字确保高对比度）
    c_sec = colors.get("secondary")
    box_inner_w = max_width - 2
    news_title_raw = "  News "
    pad_left = max(0, (max_width - 8) // 2)
    centered_title = (" " * pad_left) + span(news_title_raw, fg=c_on_sec, bg=c_sec, bold=True, size="large")
    lines.append(centered_title)

    # 顶部边框（保留左右两角，无中间竖线）
    lines.append(span(f"┌{'─' * box_inner_w}┐", fg=c_border))

    news_list = event_data.get("news", [])
    if not news_list:
        lines.append(span(" 正在同步 RSS 订阅源...", fg=c_sub))
    else:
        for item in news_list[:12]:
            src_name = item.get("source", "新闻")
            tag = f" [{src_name}·{item['time']}] "
            tag_w = sum(2 if ord(ch) > 127 else 1 for ch in tag)
            avail_w = max_width - 1 - tag_w
  
            # 第一行样式：标签 + 标题（可在此调整 fg 颜色或 bold 加粗）
            raw_title = re.sub(r"[\x00-\x1f\x7f]", "", item["title"]).strip()
            title_trimmed = truncate_display_width(raw_title, avail_w)
            lines.append(
                span(escape_pango(tag), fg=c_pri, bold=True) +
                span(escape_pango(title_trimmed), fg=c_txt, bold=True)
            )
    # 底部边框（保留左右两角）
    lines.append(span(f"└{'─' * box_inner_w}┘", fg=c_border))

    return lines

def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--update-cache":
        fetch_event_data_background()
        return

    state = load_state()

    if len(sys.argv) > 1:
        action = sys.argv[1]
        if action == "toggle_alt":
            state["alt"] = not state.get("alt", False)
        elif action == "toggle_mode":
            state["mode"] = "month" if state.get("mode") == "year" else "year"
            state["year_offset"] = 0
        elif action == "scroll_up":
            state["year_offset"] = state.get("year_offset", 0) + 1
        elif action == "scroll_down":
            state["year_offset"] = state.get("year_offset", 0) - 1
        save_state(state)

    now = datetime.now(TZ)
    colors = get_matugen_colors()

    if state.get("alt"):
        bar_text = now.strftime("%a, %b %d %Y  ")
    else:
        bar_text = now.strftime("%H:%M %Z  ")

    cal_rows, total_w = build_boxed_calendar(now, state, colors)
    #判断当前模式是否为月模式
    is_month_mode = (
        state.get("view") == "month"
        or state.get("cal_mode") == "month"
        or state.get("mode") == "month"
    )

    if is_month_mode:
        # 月模式：只保留日历
        all_lines = cal_rows
    else:
        # 年模式：完整显示日历 + Todo List + Event
        todo_rows = build_todo_section(colors, max_width=total_w)
        event_rows = build_event_section(now, colors, max_width=total_w)
        all_lines = cal_rows + [""] + todo_rows + [""] + event_rows

    tooltip = f"<span font_family='JetBrainsMono NF, JetBrainsMono Nerd Font, monospace' size='medium'>{chr(10).join(all_lines)}</span>"
    #每五秒刷新数据并打印，查看是否有todo文件更新
    print(json.dumps({"text": bar_text, "tooltip": tooltip}, ensure_ascii=False))

if __name__ == "__main__":
    main()
