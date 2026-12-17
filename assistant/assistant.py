#!/usr/bin/env python3
"""Standalone Siri-like floating assistant for Niri + GTK4 layer shell.

Local lookup handles applications, files, weather and todo.md. Free-form
messages are handled by the local assistant: DeepSeek chat API with a local
bash tool, so commands run on the user's machine and progress is shown in the
conversation.
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import math
import hashlib
import html
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import urllib.parse
import zipfile
import urllib.request
from configparser import ConfigParser

import requests
from dataclasses import dataclass, field
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")

import cairo
from gi.repository import Gdk, Gio, GLib, Gtk, Pango, Gtk4LayerShell as LayerShell

HOME = Path.home()
CONFIG_DIR = HOME / ".config/assistant"
TODO_PATH = HOME / ".config/niri/waybar/todo.md"
WEATHER_LOCATION = "Weather"
AI_CHAT_SCRIPT = HOME / ".config/eww/scripts/ai-chat.sh"
AI_LOG = HOME / ".cache/eww-ai.log"
DSH_BRIDGE = HOME / ".config/eww/scripts/dsh_bridge.py"
DSH_STATE = HOME / ".cache/assistant-dsh.json"
AVATAR_PATH = CONFIG_DIR / "dafeiyu.png"
WEATHER_CACHE_DIR = HOME / ".cache/assistant/weather"
IMAGE_CACHE_DIR = HOME / ".cache/assistant/images"
WAYBAR_WEATHER_SCRIPT = HOME / ".config/niri/waybar/modules/weather.py"
WAYBAR_WEATHER_CACHE = HOME / ".cache/waybar_weather/data.json"
PID_FILE = HOME / ".cache/assistant.pid"
WINDOW_WIDTH = 760

SECRETS_FILE = HOME / ".config/eww/secrets.conf"
API_ENDPOINT = "https://api.deepseek.com/chat/completions"
API_DEFAULT_MODEL = "deepseek-chat"
MAX_TOOL_ROUNDS = 16
DEFAULT_COMMAND_TIMEOUT = 1800

API_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": (
                "Run a shell command on the user's local Arch Linux machine as the current user. "
                "Use this to inspect or change local files, processes, packages, and settings. "
                "For commands that need root, use `pkexec` (never `sudo`; there is no TTY). "
                "The assistant streams stdout/stderr and the exit status to the conversation while it runs."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to run with bash -lc.",
                    },
                    "timeout": {
                        "type": "integer",
                        "description": "Optional command timeout in seconds, between 5 and 1800.",
                    },
                },
                "required": ["command"],
            },
        },
    }
]

APP_DIRS = [
    HOME / ".local/share/applications",
    Path("/usr/share/applications"),
    HOME / ".local/share/flatpak/exports/share/applications",
    Path("/var/lib/flatpak/exports/share/applications"),
]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

@dataclass
class AppEntry:
    desktop_id: str
    name: str
    icon: str = ""
    path: Path | None = None
    generic: str = "Application"


@dataclass
class Result:
    kind: str
    title: str
    subtitle: str = ""
    icon_name: str = ""
    icon_path: str = ""
    payload: object = None


def clear_box(box: Gtk.Box) -> None:
    child = box.get_first_child()
    while child is not None:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def fuzzy_score(needle: str, haystack: str) -> int:
    needle = needle.strip().lower()
    haystack = haystack.strip().lower()
    if not needle or not haystack:
        return 0
    if needle == haystack:
        return 100
    if haystack.startswith(needle):
        return 80
    if any(word.startswith(needle) for word in haystack.split()):
        return 65
    if needle in haystack:
        return 45
    # conservative subsequence matching, useful for "ff" -> Firefox
    pos = 0
    for char in needle:
        pos = haystack.find(char, pos)
        if pos < 0:
            return 0
        pos += 1
    return 15


def today_iso() -> str:
    return dt.date.today().isoformat()


def read_config() -> dict:
    cfg = {
        "todo_path": str(TODO_PATH),
        "weather_location": WEATHER_LOCATION,
        "api_model": API_DEFAULT_MODEL,
    }
    path = CONFIG_DIR / "config.json"
    try:
        if path.exists():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update({k: v for k, v in loaded.items() if isinstance(v, (str, bool))})
    except Exception:
        pass
    return cfg


def read_secrets() -> dict[str, str]:
    """Read the user's Eww secrets file without invoking a shell."""
    values: dict[str, str] = {}
    try:
        for raw in SECRETS_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
                continue
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[key] = value
    except Exception:
        pass
    return values


def apply_secret_env() -> None:
    """Make the proxy settings in secrets.conf available to API and commands."""
    secrets = read_secrets()
    for name in ("http_proxy", "https_proxy", "all_proxy"):
        value = secrets.get(name)
        if not value:
            continue
        os.environ.setdefault(name, value)
        os.environ.setdefault(name.upper(), value)


def deepseek_api_key() -> str:
    return str(read_secrets().get("DEEPSEEK_API_KEY") or "").strip()


def relative_path(path: str | Path) -> str:
    sp = str(path)
    home = str(HOME) + "/"
    if sp.startswith(home):
        return "~/" + sp[len(home):]
    return sp


def human_size(path: str | Path) -> str:
    try:
        value = Path(path).stat().st_size
    except Exception:
        return ""
    units = ("B", "KB", "MB", "GB", "TB")
    size = float(value)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def read_last_messages(limit: int = 30) -> list[dict]:
    if not AI_LOG.exists():
        return []
    try:
        raw = AI_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return []
    messages: list[dict] = []
    for line in raw[-limit:]:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict) and obj.get("role") in {"user", "ai", "thinking"}:
            messages.append(obj)
    return messages


# ---------------------------------------------------------------------------
# applications
# ---------------------------------------------------------------------------

def load_apps() -> list[AppEntry]:
    apps: list[AppEntry] = []
    seen: set[str] = set()
    for directory in APP_DIRS:
        try:
            files = sorted(directory.glob("*.desktop"))
        except Exception:
            continue
        for path in files:
            desktop_id = path.name
            if desktop_id in seen:
                continue
            try:
                cp = ConfigParser(interpolation=None, strict=False)
                cp.optionxform = str
                cp.read(path, encoding="utf-8")
                if "Desktop Entry" not in cp:
                    continue
                entry = cp["Desktop Entry"]
                if entry.get("Type", "").strip() != "Application":
                    continue
                if entry.get("Hidden", "").strip().lower() == "true":
                    continue
                if entry.get("NoDisplay", "").strip().lower() == "true":
                    continue
                try_exec = entry.get("TryExec", "").strip()
                if try_exec:
                    if "/" in try_exec:
                        if not Path(try_exec).exists():
                            continue
                    elif not shutil.which(try_exec):
                        continue
                name = (
                    entry.get("Name[zh_CN]")
                    or entry.get("Name[zh]")
                    or entry.get("Name")
                    or desktop_id[:-8]
                ).strip()
                if not name:
                    continue
                generic = (
                    entry.get("GenericName[zh_CN]")
                    or entry.get("GenericName")
                    or "Application"
                ).strip()
                apps.append(AppEntry(
                    desktop_id=desktop_id,
                    name=name,
                    icon=entry.get("Icon", "").strip(),
                    path=path,
                    generic=generic,
                ))
                seen.add(desktop_id)
            except Exception:
                continue
    apps.sort(key=lambda app: app.name.lower())
    return apps


def launch_app(app: AppEntry) -> None:
    try:
        subprocess.Popen(
            ["gtk-launch", app.desktop_id],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        if app.path is not None:
            try:
                subprocess.Popen(
                    ["gio", "launch", str(app.path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except Exception:
                pass


# ---------------------------------------------------------------------------
# weather
# ---------------------------------------------------------------------------

def weather_cache_path(city: str) -> Path:
    WEATHER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(city.strip().lower().encode("utf-8")).hexdigest()[:12]
    return WEATHER_CACHE_DIR / f"{digest}.json"


WAYBAR_WMO = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    56: "Light freezing drizzle", 57: "Dense freezing drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    66: "Light freezing rain", 67: "Heavy freezing rain",
    71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Slight rain showers", 81: "Moderate rain showers", 82: "Violent rain showers",
    85: "Slight snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with slight hail", 99: "Thunderstorm with heavy hail",
}


WAYBAR_WMO_GLYPH = {
    0: "󰖙", 1: "󰖕", 2: "󰖕", 3: "󰖐",
    45: "󰖑", 48: "󰖑",
    51: "󰖗", 53: "󰖗", 55: "󰖗", 56: "󰖗", 57: "󰖗",
    61: "󰖖", 63: "󰖖", 65: "󰖖", 66: "󰖖", 67: "󰖖",
    71: "󰖘", 73: "󰖘", 75: "󰼶", 77: "󰖘",
    80: "󰖗", 81: "󰖖", 82: "󰖖", 85: "󰖘", 86: "󰼶",
    95: "󰖓", 96: "󰖒", 99: "󰖒",
}


def weather_glyph(code) -> str:
    try:
        return WAYBAR_WMO_GLYPH.get(int(code), "󰼯")
    except Exception:
        return "󰼯"


def compass_direction(deg) -> str:
    try:
        value = float(deg) % 360
    except Exception:
        return ""
    names = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
             "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return names[int((value + 11.25) / 22.5) % 16]


def short_clock(value) -> str:
    text = str(value or "")
    return text.split("T")[-1][:5] if "T" in text else text


def waybar_weather_env() -> dict:
    """Read the Waybar weather location that is configured in Niri's env block."""
    env = {}
    config = HOME / ".config/niri/config.kdl"
    try:
        text = config.read_text(encoding="utf-8")
    except Exception:
        return env
    for key in ("WAYBAR_WEATHER_LAT", "WAYBAR_WEATHER_LON", "WAYBAR_WEATHER_CITY"):
        m = re.search(rf'\b{key}\s+"([^"]*)"', text)
        if m:
            env[key] = m.group(1)
    return env


def fetch_weather(city: str = "") -> dict:
    """Refresh and read the same Waybar custom/weather data used by the bar.

    The location is intentionally the Waybar/Niri configuration; the assistant
    does not maintain a separate weather source.
    """
    env = os.environ.copy()
    env.update(waybar_weather_env())
    script_error = ""
    try:
        if WAYBAR_WEATHER_SCRIPT.exists():
            proc = subprocess.run(
                [sys.executable, str(WAYBAR_WEATHER_SCRIPT)],
                capture_output=True, text=True, timeout=20, env=env,
            )
            if proc.returncode != 0:
                script_error = (proc.stderr or "").strip()[-200:]
    except Exception as exc:
        script_error = str(exc)

    raw = None
    try:
        raw = json.loads(WAYBAR_WEATHER_CACHE.read_text(encoding="utf-8"))
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        return {
            "city": city, "loc": env.get("WAYBAR_WEATHER_CITY", "Waybar"),
            "temp": "--", "feels": "--", "desc": "weather unavailable",
            "humidity": "--", "wind": "--", "max": "--", "min": "--",
            "updated": "", "error": script_error or "Waybar weather cache not available",
            "daily": [], "today": {}, "wind_dir": "", "precip": "--", "uv": "--",
            "sunrise": "", "sunset": "", "code": 0,
        }

    cur = raw.get("current") or {}
    daily = raw.get("daily") or {}
    code = cur.get("weather_code", 0)
    temp = cur.get("temperature_2m", "--")
    feels = cur.get("apparent_temperature", "--")
    try:
        if isinstance(temp, (int, float)):
            temp_display = f"{temp:.0f}"
        else:
            temp_display = str(temp)
        feels_display = f"{feels:.1f}" if isinstance(feels, (int, float)) else str(feels)
    except Exception:
        temp_display, feels_display = str(temp), str(feels)

    mins = daily.get("temperature_2m_min") or []
    maxs = daily.get("temperature_2m_max") or []
    dates = daily.get("time") or []
    codes = daily.get("weather_code") or []
    rains = daily.get("precipitation_probability_max") or []
    sunrises = daily.get("sunrise") or []
    sunsets = daily.get("sunset") or []
    tmin = mins[0] if mins else "--"
    tmax = maxs[0] if maxs else "--"
    current_time = str(cur.get("time", ""))
    updated = current_time.split("T")[-1] if "T" in current_time else current_time

    forecast: list[dict] = []
    for index, date_text in enumerate(dates[:7]):
        day_code = codes[index] if index < len(codes) else 0
        try:
            day_label = dt.datetime.strptime(str(date_text), "%Y-%m-%d").strftime("%a")
        except Exception:
            day_label = str(date_text)
        forecast.append({
            "date": str(date_text),
            "label": day_label,
            "code": day_code,
            "desc": WAYBAR_WMO.get(day_code, "Unknown"),
            "max": maxs[index] if index < len(maxs) else "--",
            "min": mins[index] if index < len(mins) else "--",
            "rain": rains[index] if index < len(rains) else "--",
            "sunrise": short_clock(sunrises[index]) if index < len(sunrises) else "",
            "sunset": short_clock(sunsets[index]) if index < len(sunsets) else "",
        })
    today = forecast[0] if forecast else {}
    return {
        "city": env.get("WAYBAR_WEATHER_CITY", "Waybar"),
        "loc": env.get("WAYBAR_WEATHER_CITY", "Waybar"),
        "temp": temp_display,
        "feels": feels_display,
        "desc": WAYBAR_WMO.get(code, "Unknown"),
        "humidity": cur.get("relative_humidity_2m", "--"),
        "wind": cur.get("wind_speed_10m", "--"),
        "wind_dir": compass_direction(cur.get("wind_direction_10m", "")),
        "max": tmax,
        "min": tmin,
        "updated": updated,
        "error": script_error,
        "code": code,
        "precip": cur.get("precipitation", "--"),
        "uv": cur.get("uv_index", "--"),
        "sunrise": today.get("sunrise", ""),
        "sunset": today.get("sunset", ""),
        "daily": forecast,
        "today": today,
    }


def parse_weather_command(query: str):
    q = query.strip()
    m = re.match(r"^weather(?:\s+(.*))?$", q, re.I)
    if m:
        rest = (m.group(1) or "").strip()
        if rest.lower() in {"怎么样", "如何", "?"} or rest == "":
            return ""
        return rest

    # Conversational Chinese forms: 查天气 / 查询天气 / 今天天气 / 北京天气怎么样
    q2 = re.sub(r"^(?:查一下|查一查|查询|查|看看|看|问一下|现在|今天|明天)\s*", "", q)
    m = re.match(r"^天气(?:怎么样|如何)?\s*(.*)$", q2)
    if m:
        rest = m.group(1).strip()
        if rest.lower() in {"怎么样", "如何", "?"} or rest == "":
            return ""
        return rest
    m = re.match(r"^(.*?)\s*天气(?:怎么样|如何)?$", q2)
    if m:
        city = m.group(1).strip()
        city = re.sub(r"^(?:今天|明天|现在)\s*", "", city).strip()
        return city or ""
    m = re.match(r"^(.*?)\s*weather(?:怎么样|如何)?$", q, re.I)
    if m:
        city = m.group(1).strip()
        return city or ""
    return False

def weather_icon(desc: str) -> str:
    d = (desc or "").lower()
    if any(x in d for x in ("thunder", "storm", "雷")):
        return "weather-storm"
    if any(x in d for x in ("snow", "sleet", "雪")):
        return "weather-snow"
    if any(x in d for x in ("rain", "shower", "drizzle", "雨")):
        return "weather-rain"
    if any(x in d for x in ("fog", "mist", "haze", "雾", "霾")):
        return "weather-fog"
    if any(x in d for x in ("overcast", "多云", "cloud", "阴")):
        return "weather-clouds"
    return "weather-clear"


# ---------------------------------------------------------------------------
# todo.md — the user's existing format is `- [YYYY-MM-DD]task`
# ---------------------------------------------------------------------------

def load_todos() -> list[dict]:
    if not TODO_PATH.exists():
        return []
    try:
        lines = TODO_PATH.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    tasks: list[dict] = []
    current: dict | None = None
    for raw in lines:
        if not raw.strip() or raw.strip().startswith("<!--"):
            continue
        m = re.match(r"^\s*-\s*\[(\d{4}-\d{2}-\d{2})\]\s*(.*)$", raw)
        if m:
            current = {
                "date": m.group(1),
                "text": m.group(2).strip(),
                "notes": [],
            }
            tasks.append(current)
        elif current is not None and raw[:1].isspace() and raw.strip():
            current["notes"].append(raw.strip())
    return tasks


def add_todo(text: str) -> dict:
    raw = re.sub(r"\s+", " ", text).strip()
    if not raw:
        raise ValueError("empty task")
    due = today_iso()
    m = re.match(r"^\[?(\d{4}-\d{2}-\d{2})\]?\s*[:：]?\s*(.+)$", raw)
    if m:
        due, raw = m.group(1), m.group(2).strip()
    if not raw:
        raise ValueError("empty task")
    TODO_PATH.parent.mkdir(parents=True, exist_ok=True)
    line = f"- [{due}]{raw}\n"
    if TODO_PATH.exists():
        existing = TODO_PATH.read_text(encoding="utf-8")
        if existing and not existing.endswith("\n"):
            existing += "\n"
        TODO_PATH.write_text(existing + line, encoding="utf-8")
    else:
        TODO_PATH.write_text(line, encoding="utf-8")
    return {"date": due, "text": raw, "notes": []}


def parse_todo_command(query: str):
    q = re.sub(r"\s+", " ", query).strip()
    if not q:
        return None
    list_words = {
        "todo", "todo list", "todos", "任务", "任务列表", "待办",
        "待办事项", "待办列表", "清单",
    }
    if q.lower() in list_words:
        return ("list", "")
    patterns = [
        r"^todo\s+(?:add|添加|新增|加)\s*[:：]?\s*(.+)$",
        r"^(?:添加|新增|新建|加个|记一下)\s*(?:一个|个)?\s*(?:任务|待办|计划)\s*[:：]?\s*(.+)$",
        r"^(?:提醒我|记得)\s*[:：]?\s*(.+)$",
        r"^(?:添加|新增|新建|制定|做)?\s*(?:任务计划|任务规划|计划)\s*[:：]?\s*(.+)$",
        r"^todo\s+(.+)$",
        r"^(?:任务|待办)\s*[:：]\s*(.+)$",
        r"^(?:任务|待办)\s+(.+)$",
    ]
    for pat in patterns:
        m = re.match(pat, q, re.I)
        if m:
            text = m.group(1).strip()
            if text and text.lower() not in {"列表", "list", "ls", "查看"}:
                return ("add", text)
    return None


# ---------------------------------------------------------------------------
# web image search
# ---------------------------------------------------------------------------

def bing_image_search(query: str, limit: int = 8) -> list[dict]:
    query = query.strip()
    if not query:
        return []
    url = (
        "https://www.bing.com/images/search?q="
        + urllib.parse.quote_plus(query)
        + "&form=HDRSC2&first=1"
    )
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
    })
    try:
        raw = urllib.request.urlopen(req, timeout=10).read().decode("utf-8", "replace")
    except Exception:
        return []
    items: list[dict] = []
    seen: set[str] = set()
    for block in re.findall(r'class="iusc"[^>]*?\bm="([^"]+)"', raw):
        try:
            meta = json.loads(html.unescape(block))
        except Exception:
            continue
        image_url = html.unescape(meta.get("murl") or "")
        thumb_url = html.unescape(meta.get("turl") or "")
        page_url = html.unescape(meta.get("purl") or "")
        if not image_url or image_url in seen:
            continue
        seen.add(image_url)
        items.append({
            "image": image_url,
            "thumb": thumb_url or image_url,
            "page": page_url,
            "query": query,
            "search_url": url,
        })
        if len(items) >= limit:
            break
    return items


def image_cache_directory(query: str) -> Path:
    digest = hashlib.sha1(query.strip().lower().encode("utf-8")).hexdigest()[:12]
    path = IMAGE_CACHE_DIR / digest
    path.mkdir(parents=True, exist_ok=True)
    return path


def download_image(url: str, target: Path, timeout: float = 8.0) -> bool:
    if target.exists() and target.stat().st_size > 0:
        return True
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
        })
        data = urllib.request.urlopen(req, timeout=timeout).read()
        if not data:
            return False
        target.write_bytes(data)
        return True
    except Exception:
        return False


def image_search(query: str, limit: int = 8) -> list[dict]:
    items = bing_image_search(query, limit)
    if not items:
        return []
    directory = image_cache_directory(query)

    def fetch(index: int, item: dict) -> dict | None:
        target = directory / f"{index}.img"
        if download_image(item.get("thumb") or item.get("image", ""), target):
            item["thumb_path"] = str(target)
            return item
        if item.get("image"):
            with_target = directory / f"{index}-full.img"
            if download_image(item["image"], with_target):
                item["thumb_path"] = str(with_target)
                return item
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda pair: fetch(*pair), enumerate(items)))
    return [item for item in results if item]


def read_waybar_palette() -> dict[str, str]:
    palette: dict[str, str] = {}
    path = HOME / ".config/niri/waybar/colors.css"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return palette
    for m in re.finditer(r"@define-color\s+([A-Za-z0-9_]+)\s+(#[0-9a-fA-F]{6})", text):
        palette[m.group(1)] = m.group(2)
    return palette


def text_search(query: str, limit: int = 8) -> list[dict]:
    q = query.strip()
    if not q or not shutil.which("rg"):
        return []
    try:
        proc = subprocess.run(
            [
                "rg", "-n", "-i", "--color", "never", "--fixed-strings",
                "--max-count", "3", "--max-filesize", "2M",
                "--glob", "!**/.cache/**", "--glob", "!**/node_modules/**",
                "--glob", "!**/.git/**", "--glob", "!**/.cargo/**",
                "--glob", "!**/.rustup/**", "--glob", "!**/.npm/**",
                "--glob", "!**/.config/google-chrome/**",
                q, str(HOME),
            ],
            capture_output=True,
            text=True,
            timeout=3.0,
        )
        lines = proc.stdout.splitlines()
    except Exception:
        return []
    results: list[dict] = []
    for line in lines:
        if len(results) >= limit:
            break
        try:
            path, lineno, snippet = line.split(":", 2)
        except ValueError:
            continue
        results.append({
            "path": path,
            "line": lineno,
            "text": snippet.strip()[:220],
        })
    return results


# ---------------------------------------------------------------------------
# file search
# ---------------------------------------------------------------------------

def file_search(query: str, limit: int = 8) -> list[str]:
    q = query.strip()
    if len(q) < 2 or not shutil.which("fd"):
        return []
    results: list[str] = []
    roots = [(HOME, 2.5), (Path("/"), 8.0)]
    for root, timeout in roots:
        if len(results) >= limit:
            break
        cmd = [
            "fd", "--type", "f", "--hidden", "--color", "never",
            "--fixed-strings", "--max-results", str(limit),
            "--exclude", ".cache", "--exclude", "node_modules",
            "--exclude", ".git", "--exclude", "Trash",
            "--exclude", ".cargo", "--exclude", ".rustup",
            "--exclude", ".npm", "--exclude", ".bun",
        ]
        if root == Path("/"):
            cmd += ["--exclude", "/proc", "--exclude", "/sys", "--exclude", "/dev"]
        cmd += [q, str(root)]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            paths = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        except Exception:
            paths = []
        for path in paths:
            if path not in results:
                results.append(path)
        if len(results) >= limit:
            break
    return results[:limit]



# ---------------------------------------------------------------------------
# folder lookup
# ---------------------------------------------------------------------------

REAL_FS_TYPES = {
    "ext2", "ext3", "ext4", "xfs", "btrfs", "vfat", "exfat", "ntfs", "ntfs3",
    "fuseblk", "f2fs", "zfs", "hfsplus", "apfs", "iso9660", "udf",
}


def folder_roots() -> list[Path]:
    roots: list[Path] = [HOME]
    seen = {str(HOME)}
    try:
        for line in Path("/proc/mounts").read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) < 3 or parts[2] not in REAL_FS_TYPES:
                continue
            mount = parts[1]
            if mount.startswith("/") and mount not in seen:
                p = Path(mount)
                if p.is_dir():
                    roots.append(p)
                    seen.add(mount)
    except Exception:
        pass
    if "/" not in seen:
        roots.append(Path("/"))
    return roots


def folder_direct_matches(query: str) -> list[str]:
    q = query.strip()
    if not q:
        return []
    candidate = Path(q).expanduser()
    if not candidate.is_absolute():
        candidate = HOME / candidate
    try:
        if candidate.is_dir():
            return [str(candidate.resolve())]
    except Exception:
        pass
    folded = q.casefold()
    matches: list[str] = []
    for root in folder_roots():
        try:
            for entry in root.iterdir():
                if entry.is_dir() and entry.name.casefold() == folded:
                    match = str(entry)
                    if match not in matches:
                        matches.append(match)
        except Exception:
            continue
    return matches


def folder_search(query: str, limit: int = 8) -> list[str]:
    direct = folder_direct_matches(query)
    if direct:
        return direct[:limit]
    q = query.strip()
    if len(q) < 2 or not shutil.which("fd"):
        return []
    results: list[str] = []
    for root in folder_roots():
        if len(results) >= limit:
            break
        try:
            proc = subprocess.run(
                [
                    "fd", "--type", "d", "--hidden", "--color", "never",
                    "--fixed-strings", "--max-results", str(limit),
                    "--exclude", ".cache", "--exclude", "node_modules",
                    "--exclude", ".git", "--exclude", "Trash",
                    "--exclude", ".cargo", "--exclude", ".rustup",
                    "--exclude", ".npm", "--exclude", ".bun",
                    q, str(root),
                ],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            paths = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        except Exception:
            paths = []
        for path in paths:
            if path not in results:
                results.append(path)
    return results[:limit]


# ---------------------------------------------------------------------------
# window
# ---------------------------------------------------------------------------

class AssistantWindow(Gtk.ApplicationWindow):
    WIDTH = 480
    IDLE_HEIGHT = 130
    TYPING_HEIGHT = 112
    CHAT_HEIGHT = 760

    def __init__(self, app: Gtk.Application):
        super().__init__(application=app)
        self.app = app
        self.config = read_config()
        self.todo_path = Path(self.config["todo_path"]).expanduser()
        self.default_city = self.config["weather_location"]
        self.apps = load_apps()

        self.view = "idle"
        self.transcript: list[dict] = []
        self._suppress = False
        self._dsh_offset = 0
        self._dsh_waiting = False
        self._dsh_pending_msg: dict | None = None
        self._pid_written = False
        self.cleanup_on_close = bool(self.config.get("cleanup_on_close", True))
        self._cleanup_done = False
        self._dsh_proc = None
        self.api_model = str(self.config.get("api_model") or API_DEFAULT_MODEL)
        self._api_history: list[dict] = []
        self._api_cancel_event: threading.Event | None = None
        self._command_proc: subprocess.Popen | None = None
        self._preview_window = None
        apply_secret_env()
        self._wave_energy = 0.0
        self._wave_phase = 0.0
        self._last_key_time = 0.0
        self.waveform_palette = read_waybar_palette()

        self.set_decorated(False)
        self.set_title("Assistant")
        self.add_css_class("assistant-window")
        self.connect("close-request", self._on_close_request)
        self._build_ui()
        self._setup_layer()
        self._write_pid()
        self._set_view("idle")

    # ---- lifecycle -----------------------------------------------------

    def _write_pid(self) -> None:
        try:
            PID_FILE.parent.mkdir(parents=True, exist_ok=True)
            PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
            self._pid_written = True
        except Exception:
            pass

    def _remove_pid(self) -> None:
        try:
            if PID_FILE.exists() and PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                PID_FILE.unlink()
        except Exception:
            pass

    def _on_close_request(self, *_args) -> bool:
        self._cleanup_dsh_tasks()
        self._close_preview()
        self._remove_pid()
        return False

    def _on_exit_signal(self, *_args) -> bool:
        self._cleanup_dsh_tasks()
        self._close_preview()
        try:
            self.close()
        except Exception:
            pass
        return False

    def _terminate_assistant_bridges(self) -> None:
        """Stop assistant-owned DSH bridge clients, never Eww's shared chat."""
        marker = ("EWW_DSH_STATE=" + str(DSH_STATE)).encode()
        tracked = self._dsh_proc
        if tracked is not None and tracked.poll() is None:
            try:
                tracked.terminate()
            except Exception:
                pass
        for proc in Path("/proc").iterdir():
            if not proc.name.isdigit():
                continue
            try:
                cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ")
                if b"dsh_bridge.py" not in cmd or b" send" not in cmd:
                    continue
                env = (proc / "environ").read_bytes().split(b"\0")
                if marker in env:
                    os.kill(int(proc.name), signal.SIGTERM)
            except Exception:
                continue

    def _rotate_dsh_state(self, label: str) -> None:
        try:
            if DSH_STATE.exists():
                stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                DSH_STATE.replace(DSH_STATE.with_name(f"{DSH_STATE.name}.{label}-{stamp}"))
        except Exception:
            pass

    def _terminate_command(self) -> None:
        proc = self._command_proc
        if proc is None or proc.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            proc.wait(timeout=1.5)
        except Exception:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _cancel_dsh_tasks(self) -> None:
        if self._api_cancel_event is not None:
            self._api_cancel_event.set()
        self._terminate_command()
        if any(message.get("pending") for message in self.transcript):
            for message in self.transcript:
                if message.get("pending"):
                    message["cancelled"] = True
                    message["kind"] = "text"
                    message["text"] = "Request cancelled."
                    message["pending"] = False
            self._render_transcript()

    def _cleanup_dsh_tasks(self) -> None:
        if self._cleanup_done:
            return
        self._cleanup_done = True
        if not self.cleanup_on_close:
            return
        self._cancel_dsh_tasks()
        self._api_history.clear()

    def _setup_layer(self) -> None:
        LayerShell.init_for_window(self)
        LayerShell.set_namespace(self, "assistant")
        LayerShell.set_layer(self, LayerShell.Layer.OVERLAY)
        LayerShell.set_keyboard_mode(self, LayerShell.KeyboardMode.ON_DEMAND)

        display = Gdk.Display.get_default()
        monitor = None
        if display is not None:
            try:
                monitor = display.get_monitors().get_item(0)
            except Exception:
                monitor = None
        if monitor is not None:
            LayerShell.set_monitor(self, monitor)
            width = monitor.get_geometry().width
        else:
            width = 3490

        self.set_default_size(self.WIDTH, self.IDLE_HEIGHT)
        LayerShell.set_anchor(self, LayerShell.Edge.TOP, True)
        LayerShell.set_anchor(self, LayerShell.Edge.RIGHT, True)
        LayerShell.set_margin(self, LayerShell.Edge.TOP, 24)
        LayerShell.set_margin(self, LayerShell.Edge.RIGHT, 328)

    def _grab_focus(self) -> bool:
        self.entry.grab_focus()
        return False

    # ---- UI construction ----------------------------------------------

    def _build_ui(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root.add_css_class("assistant-shell")
        root.set_size_request(self.WIDTH - 32, -1)
        self.root = root

        # Button row: Siri-style close button lives above the content.
        self.topbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.topbar.add_css_class("assistant-topbar")
        self.close_btn = Gtk.Button(label="✕")
        self.close_btn.add_css_class("siri-close")
        self.close_btn.set_halign(Gtk.Align.START)
        self.close_btn.set_valign(Gtk.Align.CENTER)
        self.close_btn.set_size_request(22, 22)
        self.close_btn.set_can_focus(False)
        self.close_btn.set_tooltip_text("Close")
        try:
            label = self.close_btn.get_child()
            label.set_halign(Gtk.Align.CENTER)
            label.set_valign(Gtk.Align.CENTER)
        except Exception:
            pass
        self.close_btn.connect("clicked", lambda *_: self.close())
        self.topbar.append(self.close_btn)
        root.append(self.topbar)

        # Siri-style idle hero (orb + greeting). Hidden while typing and while
        # the conversation is being shown.
        self.hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.hero.add_css_class("siri-hero")
        self.hero.set_halign(Gtk.Align.CENTER)
        self.hero.set_valign(Gtk.Align.CENTER)
        self.hero.set_hexpand(True)
        self.hero.set_vexpand(True)
        sub = Gtk.Label(label="Type start for commands")
        sub.add_css_class("siri-sub")
        sub.set_halign(Gtk.Align.CENTER)
        self.hero.append(sub)
        root.append(self.hero)

        # Conversation transcript. It has a constrained height so the window
        # can grow downward from the input field as the conversation grows.
        self.transcript_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.transcript_box.add_css_class("dialogue-box")
        self.transcript_scroll = Gtk.ScrolledWindow()
        self.transcript_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.EXTERNAL)
        self.transcript_scroll.set_vexpand(True)
        self.transcript_scroll.set_hexpand(True)
        self.transcript_scroll.set_min_content_height(0)
        self.transcript_scroll.set_max_content_height(267)
        self.transcript_scroll.set_propagate_natural_height(False)
        self.transcript_scroll.add_css_class("assistant-scroll")
        self.transcript_scroll.set_child(self.transcript_box)

        self.transcript_scroll.set_visible(False)
        root.append(self.transcript_scroll)

        # Input stays at the bottom of the Siri-like window.
        input_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.input_row = input_row
        self.entry = Gtk.Entry()
        self.entry.add_css_class("assistant-entry")
        self.entry.set_hexpand(True)
        self.entry.set_has_frame(False)
        self.entry.set_alignment(0.5)
        self.entry.set_placeholder_text("Ask anything…")
        self.entry.connect("changed", self._on_changed)
        self.entry.connect("activate", self._on_activate)
        input_row.append(self.entry)
        root.append(input_row)

        # Typing-reactive Siri-style waveform below the input.
        self.waveform = Gtk.DrawingArea()
        self.waveform.set_content_height(64)
        self.waveform.set_hexpand(True)
        self.waveform.add_css_class("assistant-waveform")
        self.waveform.set_draw_func(self._draw_waveform)
        self.bottom_overlay = Gtk.Overlay()
        self.bottom_overlay.set_hexpand(True)
        self.bottom_overlay.set_child(self.waveform)
        self.input_key = Gtk.Button(label="󰌌")
        self.input_key.add_css_class("assistant-input-key")
        self.input_key.set_halign(Gtk.Align.START)
        self.input_key.set_valign(Gtk.Align.END)
        self.input_key.set_margin_start(2)
        self.input_key.set_can_focus(False)
        self.input_key.set_tooltip_text("Input")
        self.input_key.connect("clicked", self._on_input_key)
        self.bottom_overlay.add_overlay(self.input_key)
        root.append(self.bottom_overlay)

        self.set_child(root)

        key = Gtk.EventControllerKey.new()
        key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key.connect("key-pressed", self._on_key)
        self.add_controller(key)
        GLib.timeout_add(500, self._poll_dsh)
        GLib.timeout_add(40, self._animate_wave)
        for sig in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, self._on_exit_signal)

    def _avatar_image(self, size: int = 44) -> Gtk.Image:
        image = Gtk.Image()
        if AVATAR_PATH.is_file():
            image.set_from_file(str(AVATAR_PATH))
        else:
            image.set_from_icon_name("dialog-information")
        image.set_pixel_size(size)
        image.add_css_class("assistant-avatar")
        image.set_halign(Gtk.Align.CENTER)
        return image

    # ---- typing-reactive waveform -------------------------------------

    def _wave_pulse(self, text: str) -> None:
        now = time.monotonic()
        delta = now - self._last_key_time if self._last_key_time else 9.0
        self._last_key_time = now
        if text:
            if delta < 0.12:
                boost = 0.55
            elif delta < 0.25:
                boost = 0.38
            elif delta < 0.50:
                boost = 0.20
            else:
                boost = 0.08
            self._wave_energy = min(1.0, max(0.18, self._wave_energy * 0.65) + boost)
        else:
            self._wave_energy *= 0.35

    def _animate_wave(self) -> bool:
        now = time.monotonic()
        if now - self._last_key_time > 0.55 and random.random() < 0.08:
            self._wave_energy = max(self._wave_energy, random.uniform(0.16, 0.55))
        self._wave_phase += 0.10 + self._wave_energy * 0.28
        self._wave_energy *= 0.92
        if self._wave_energy < 0.002:
            self._wave_energy = 0.0
        self.waveform.queue_draw()
        return True

    @staticmethod
    def _hex_rgb(value: str) -> tuple[float, float, float]:
        try:
            h = value.lstrip("#")
            if len(h) == 6:
                return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
        except Exception:
            pass
        return (0.6, 0.8, 0.7)

    def _draw_waveform(self, area, cr, width, height) -> None:
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        palette = self.waveform_palette or {}
        primary = self._hex_rgb(palette.get("primary", "#99d4a3"))
        tertiary = self._hex_rgb(palette.get("tertiary", "#a2ced8"))
        secondary = self._hex_rgb(palette.get("secondary", "#b7ccb7"))
        muted = self._hex_rgb(palette.get("on_surface_variant", "#c1c9be"))

        cy = height / 2.0
        cr.set_source_rgba(*muted, 0.22)
        cr.set_line_width(1.0)
        cr.move_to(0, cy)
        cr.line_to(width, cy)
        cr.stroke()

        energy = max(0.0, min(1.0, self._wave_energy))
        count = max(24, int(width / 7))
        bar_width = max(1.2, (width / count) * 0.45)
        gradient = cairo.LinearGradient(0, 0, width, 0)
        gradient.add_color_stop_rgb(0.0, *secondary)
        gradient.add_color_stop_rgb(0.5, *primary)
        gradient.add_color_stop_rgb(1.0, *tertiary)
        cr.set_source(gradient)
        for index in range(count):
            t = index / max(1, count - 1)
            envelope = math.exp(-((t - 0.5) / 0.24) ** 2)
            wobble = 0.5 + 0.5 * math.sin(self._wave_phase + index * 0.42)
            pulse = 0.5 + 0.5 * math.sin(self._wave_phase * 1.7 + index * 0.87)
            level = 0.06 + energy * 0.94
            amplitude = height * 0.50 * envelope * level * (0.25 + 0.45 * wobble + 0.30 * pulse)
            amplitude = min(amplitude, height * 0.50)
            x = t * width
            cr.rectangle(x - bar_width / 2, cy - amplitude, bar_width, amplitude * 2)
            cr.fill()

    # ---- view switching ------------------------------------------------

    def _set_view(self, view: str, focus: bool = True) -> None:
        self.view = view
        self.hero.set_visible(view == "idle")
        self.transcript_scroll.set_visible(view == "conversation")
        self.topbar.set_visible(view == "conversation")
        show_input = view != "conversation"
        self.input_row.set_visible(show_input)
        self.input_key.set_visible(view == "conversation")
        self.waveform.set_visible(True)
        heights = {
            "idle": self.IDLE_HEIGHT,
            "typing": self.TYPING_HEIGHT,
            "conversation": self.CHAT_HEIGHT,
        }
        self.set_default_size(self.WIDTH, heights.get(view, self.IDLE_HEIGHT))
        self.queue_resize()
        if focus and show_input:
            self.entry.grab_focus()

    def _on_input_key(self, *_args) -> None:
        self._set_view("idle")
        self.entry.grab_focus()

    def _on_changed(self, entry: Gtk.Entry) -> None:
        if self._suppress:
            return
        text = entry.get_text().strip()
        self._wave_pulse(text)
        if text:
            if self.view == "idle":
                self._set_view("typing", focus=False)
        elif self.view == "typing":
            self._set_view("conversation" if self.transcript else "idle")

    def _on_activate(self, _entry: Gtk.Entry) -> None:
        text = self.entry.get_text().strip()
        if not text:
            if self.view == "typing":
                self._set_view("conversation" if self.transcript else "idle")
            return
        self._submit(text)

    def _on_key(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        modifier_keys = {
            Gdk.KEY_Shift_L, Gdk.KEY_Shift_R, Gdk.KEY_Control_L, Gdk.KEY_Control_R,
            Gdk.KEY_Alt_L, Gdk.KEY_Alt_R, Gdk.KEY_Super_L, Gdk.KEY_Super_R,
            Gdk.KEY_Meta_L, Gdk.KEY_Meta_R, Gdk.KEY_Caps_Lock,
        }
        if self.entry.has_focus() and keyval not in modifier_keys:
            self._wave_pulse("key")
        if keyval in (Gdk.KEY_Up, Gdk.KEY_Down) and self.view == "conversation" and not self.entry.get_text().strip():
            adj = self.transcript_scroll.get_vadjustment()
            if adj is not None:
                step = 42
                adj.set_value(adj.get_value() + (-step if keyval == Gdk.KEY_Up else step))
            return True
        return False

    # ---- transcript ----------------------------------------------------

    def _append(self, message: dict) -> None:
        self.transcript.append(message)
        self._render_transcript()

    def _remove_message(self, message: dict | None) -> None:
        if message is None:
            return
        try:
            self.transcript.remove(message)
        except ValueError:
            return

    def _replace_message(self, message: dict | None, replacements: list[dict]) -> None:
        if message is None:
            self.transcript.extend(replacements)
            self._render_transcript()
            return
        try:
            index = self.transcript.index(message)
        except ValueError:
            self.transcript.extend(replacements)
        else:
            self.transcript[index:index + 1] = replacements
        self._render_transcript()

    def _render_transcript(self) -> None:
        clear_box(self.transcript_box)
        for message in self.transcript:
            role = message.get("role", "assistant")
            kind = message.get("kind", "text")
            if role == "user":
                row = self._bubble_row(message, "user")
                self.transcript_box.append(row)
            elif kind in {"thinking", "text"}:
                row = self._bubble_row(message, "thinking" if kind == "thinking" else "assistant")
                self.transcript_box.append(row)
            elif kind == "weather":
                card = self._weather_message_card(message.get("data") or {})
                self.transcript_box.append(card)
            elif kind == "todo":
                self.transcript_box.append(self._todo_message_card(message.get("tasks") or []))
            elif kind == "files":
                self.transcript_box.append(self._file_message_card(message.get("paths") or []))
            elif kind == "apps":
                self.transcript_box.append(self._app_message_card(message.get("apps") or []))
            elif kind == "folders":
                self.transcript_box.append(self._folder_message_card(message.get("folders") or []))
            elif kind == "images":
                self.transcript_box.append(self._image_message_card(message))
            elif kind == "texts":
                self.transcript_box.append(self._text_message_card(message))
            elif kind == "start":
                self.transcript_box.append(self._start_message_card(message))
        GLib.idle_add(self._scroll_transcript_bottom)

    def _bubble_row(self, message: dict, css_role: str) -> Gtk.Box:
        is_user = css_role == "user"
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        row.add_css_class("dialogue-row")
        row.set_halign(Gtk.Align.END if is_user else Gtk.Align.START)
        bubble = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        bubble.add_css_class("dialogue-bubble")
        bubble.add_css_class(css_role)
        text = str(message.get("text", ""))
        label = Gtk.Label(label=text)
        label.add_css_class("dialogue-text")
        label.set_wrap(True)
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_max_width_chars(58)
        label.set_xalign(0)
        label.set_selectable(True)
        bubble.append(label)
        time_text = message.get("time") or ""
        if time_text:
            meta = Gtk.Label(label=time_text)
            meta.add_css_class("dialogue-time")
            meta.set_xalign(0)
            bubble.append(meta)
        row.append(bubble)
        return row

    def _scroll_transcript_bottom(self) -> bool:
        adj = self.transcript_scroll.get_vadjustment()
        if adj is not None:
            adj.set_value(max(0.0, adj.get_upper() - adj.get_page_size()))
        return False

    # ---- transcript cards ---------------------------------------------

    @staticmethod
    def _weather_metric(icon: str, label: str, value: str) -> Gtk.Box:
        chip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        chip.add_css_class("weather-metric")
        chip.set_hexpand(True)
        glyph = Gtk.Label(label=icon)
        glyph.add_css_class("weather-metric-icon")
        glyph.set_valign(Gtk.Align.CENTER)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        texts.set_hexpand(True)
        texts.set_valign(Gtk.Align.CENTER)
        name = Gtk.Label(label=label)
        name.add_css_class("weather-metric-label")
        name.set_xalign(0)
        val = Gtk.Label(label=str(value))
        val.add_css_class("weather-metric-value")
        val.set_xalign(0)
        texts.append(name)
        texts.append(val)
        chip.append(glyph)
        chip.append(texts)
        return chip

    def _weather_day_cell(self, day: dict, today: bool) -> Gtk.Box:
        cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        cell.add_css_class("weather-day")
        cell.set_hexpand(True)
        if today:
            cell.add_css_class("weather-day-today")
        name = Gtk.Label(label=str(day.get("label", "")))
        name.add_css_class("weather-day-name")
        icon = Gtk.Label(label=weather_glyph(day.get("code")))
        icon.add_css_class("weather-day-icon")
        high = Gtk.Label(label=f"{day.get('max', '--')}°")
        high.add_css_class("weather-day-high")
        low = Gtk.Label(label=f"{day.get('min', '--')}°")
        low.add_css_class("weather-day-low")
        rain = Gtk.Label(label=f"{day.get('rain', '--')}%")
        rain.add_css_class("weather-day-rain")
        for widget in (name, icon, high, low, rain):
            widget.set_halign(Gtk.Align.CENTER)
            widget.set_valign(Gtk.Align.CENTER)
            cell.append(widget)
        name.set_size_request(-1, 16)
        icon.set_size_request(-1, 25)
        high.set_size_request(-1, 17)
        low.set_size_request(-1, 15)
        rain.set_size_request(-1, 14)
        return cell

    def _weather_message_card(self, data: dict) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("weather-card")

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        loc = Gtk.Label(label=f"󰍎  {data.get('loc', data.get('city', ''))}")
        loc.add_css_class("weather-loc")
        loc.set_xalign(0)
        loc.set_hexpand(True)
        loc.set_valign(Gtk.Align.CENTER)
        updated = Gtk.Label(label=f"Updated {data.get('updated', '')}" if data.get("updated") else "")
        updated.add_css_class("weather-updated")
        updated.set_xalign(1)
        updated.set_valign(Gtk.Align.CENTER)
        header.append(loc)
        header.append(updated)
        card.append(header)

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        icon = Gtk.Label(label=weather_glyph(data.get("code")))
        icon.add_css_class("weather-icon")
        icon.set_valign(Gtk.Align.CENTER)
        temp = Gtk.Label(label=f"{data.get('temp', '--')}°")
        temp.add_css_class("weather-temp")
        temp.set_valign(Gtk.Align.CENTER)
        summary = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        summary.set_hexpand(True)
        summary.set_valign(Gtk.Align.CENTER)
        desc = Gtk.Label(label=str(data.get("desc", "--")))
        desc.add_css_class("weather-desc")
        desc.set_xalign(0)
        detail = Gtk.Label(
            label=(
                f"Feels like {data.get('feels', '--')}° · "
                f"H {data.get('max', '--')}° / L {data.get('min', '--')}°"
            )
        )
        detail.add_css_class("weather-detail")
        detail.set_xalign(0)
        detail.set_wrap(True)
        summary.append(desc)
        summary.append(detail)
        hero.append(icon)
        hero.append(temp)
        hero.append(summary)
        card.append(hero)

        metrics = Gtk.Grid()
        metrics.add_css_class("weather-metrics")
        metrics.set_column_homogeneous(True)
        metrics.set_column_spacing(6)
        metrics.set_row_spacing(5)
        wind = f"{data.get('wind', '--')} km/h"
        if data.get("wind_dir"):
            wind += f" {data.get('wind_dir')}"
        metric_items = [
            ("󰖎", "HUMIDITY", f"{data.get('humidity', '--')}%"),
            ("󰖝", "WIND", wind),
            ("󰖗", "RAIN", f"{data.get('precip', '--')} mm"),
            ("󰓄", "UV INDEX", str(data.get("uv", "--"))),
        ]
        for index, (glyph, label, value) in enumerate(metric_items):
            metrics.attach(self._weather_metric(glyph, label, value), index % 2, index // 2, 1, 1)
        card.append(metrics)

        daily = data.get("daily") or []
        today = data.get("today") or (daily[0] if daily else {})
        if today:
            today_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            today_box.add_css_class("weather-today")
            try:
                full_date = dt.datetime.strptime(str(today.get("date", "")), "%Y-%m-%d").strftime("%A, %d %B")
            except Exception:
                full_date = str(today.get("date", ""))
            header_today = Gtk.Label(label=f"Today · {full_date}" if full_date else "Today")
            header_today.add_css_class("weather-section-title")
            header_today.set_xalign(0)
            today_box.append(header_today)
            today_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            today_row.set_valign(Gtk.Align.CENTER)
            today_icon = Gtk.Label(label=weather_glyph(today.get("code")))
            today_icon.add_css_class("weather-today-icon")
            today_icon.set_valign(Gtk.Align.CENTER)
            today_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            today_text.set_hexpand(True)
            today_text.set_valign(Gtk.Align.CENTER)
            today_desc = Gtk.Label(label=str(today.get("desc", "")))
            today_desc.add_css_class("weather-today-desc")
            today_desc.set_xalign(0)
            today_line = Gtk.Label(
                label=f"H {today.get('max', '--')}° / L {today.get('min', '--')}° · Rain {today.get('rain', '--')}%"
            )
            today_line.add_css_class("weather-today-detail")
            today_line.set_xalign(0)
            today_line.set_wrap(True)
            today_text.append(today_desc)
            today_text.append(today_line)
            today_row.append(today_icon)
            today_row.append(today_text)
            today_box.append(today_row)
            card.append(today_box)

        if daily:
            week_title = Gtk.Label(label="7-DAY FORECAST")
            week_title.add_css_class("weather-section-title")
            week_title.set_xalign(0)
            card.append(week_title)
            week = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
            week.add_css_class("weather-week")
            week.set_homogeneous(True)
            week.set_hexpand(True)
            for index, day in enumerate(daily[:7]):
                week.append(self._weather_day_cell(day, index == 0))
            card.append(week)

        if today.get("sunrise") or today.get("sunset"):
            footer = Gtk.Label(
                label=f"󰖜 {today.get('sunrise', '--')}  ·  󰖛 {today.get('sunset', '--')}"
            )
            footer.add_css_class("weather-sun")
            footer.set_xalign(0)
            card.append(footer)

        if data.get("error"):
            err = Gtk.Label(label=str(data["error"]))
            err.add_css_class("inline-error")
            err.set_xalign(0)
            err.set_wrap(True)
            card.append(err)
        return card

    def _todo_message_card(self, tasks: list[dict]) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        card.add_css_class("response-card")
        heading = Gtk.Label(label=f"Todo List · {len(tasks)}")
        heading.add_css_class("card-heading")
        heading.set_xalign(0)
        card.append(heading)
        if not tasks:
            empty = Gtk.Label(label="No tasks in todo.md")
            empty.add_css_class("empty-note")
            empty.set_xalign(0)
            card.append(empty)
        else:
            for task in tasks:
                row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                row.add_css_class("task-row")
                top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                date = Gtk.Label(label=str(task.get("date", "")))
                date.add_css_class("task-date")
                date.set_valign(Gtk.Align.START)
                top.append(date)
                text = Gtk.Label(label=str(task.get("text", "")))
                text.add_css_class("task-text")
                text.set_xalign(0)
                text.set_wrap(True)
                text.set_hexpand(True)
                top.append(text)
                row.append(top)
                for note in task.get("notes", []):
                    note_label = Gtk.Label(label=f"· {note}")
                    note_label.add_css_class("task-note")
                    note_label.set_xalign(0)
                    note_label.set_wrap(True)
                    row.append(note_label)
                card.append(row)
        path = Gtk.Label(label=relative_path(self.todo_path))
        path.add_css_class("card-path")
        path.set_xalign(0)
        card.append(path)
        return card

    def _start_message_card(self, message: dict) -> Gtk.Box:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.add_css_class("start-header")
        row.append(self._avatar_image(40))
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        user = str(message.get("user", "") or "there")
        greeting = Gtk.Label(label=f"Hi, {user}.")
        greeting.add_css_class("start-greeting")
        greeting.set_xalign(0)
        date = Gtk.Label(label=str(message.get("date", "")))
        date.add_css_class("start-date")
        date.set_xalign(0)
        subtitle = Gtk.Label(label=str(message.get("subtitle", "")))
        subtitle.add_css_class("start-subtitle")
        subtitle.set_xalign(0)
        texts.append(greeting)
        texts.append(date)
        texts.append(subtitle)
        row.append(texts)
        return row

    def _text_message_card(self, message: dict) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        card.add_css_class("response-card")
        query = str(message.get("query", ""))
        heading = Gtk.Label(label=f"Text search · {query}")
        heading.add_css_class("card-heading")
        heading.set_xalign(0)
        card.append(heading)
        for result in (message.get("results") or []):
            button = Gtk.Button()
            button.add_css_class("link-row")
            button.set_can_focus(False)
            row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            title = Gtk.Label(label=f"{Path(str(result.get('path', ''))).name}:{result.get('line', '')}")
            title.add_css_class("link-title")
            title.set_xalign(0)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            title.set_max_width_chars(56)
            sub = Gtk.Label(label=f"{relative_path(str(result.get('path', '')))} · {result.get('text', '')}")
            sub.add_css_class("link-sub")
            sub.set_xalign(0)
            sub.set_ellipsize(Pango.EllipsizeMode.END)
            sub.set_max_width_chars(80)
            row.append(title)
            row.append(sub)
            button.set_child(row)
            button._assistant_path = str(result.get("path", ""))
            button.connect("clicked", self._open_file)
            card.append(button)
        return card

    @staticmethod
    def _file_badge(path: str) -> tuple[str, str]:
        suffix = Path(path).suffix.lower().lstrip(".")
        label = (suffix or "file").upper()[:4]
        if suffix in {"zip", "cbz", "rar", "7z", "gz", "xz", "bz2", "tar", "zst", "cbr"}:
            variant = "archive"
        elif suffix in {"png", "jpg", "jpeg", "webp", "gif", "bmp", "svg", "avif"}:
            variant = "image"
        elif suffix in {"mp3", "flac", "wav", "m4a", "ogg", "opus"}:
            variant = "audio"
        elif suffix in {"mp4", "mkv", "webm", "mov", "avi", "ts"}:
            variant = "video"
        elif suffix in {"pdf", "epub", "mobi", "djvu"}:
            variant = "document"
        elif suffix in {"txt", "md", "rst", "log", "json", "yaml", "yml", "toml", "ini", "conf", "py", "sh", "js", "ts", "css", "html"}:
            variant = "text"
        else:
            variant = "other"
        return label, variant

    def _file_row(self, path: str) -> Gtk.Button:
        button = Gtk.Button()
        button.add_css_class("file-row")
        button.set_can_focus(False)
        button.set_hexpand(True)
        button.set_tooltip_text(f"{path}\nClick to preview")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_hexpand(True)

        label_text, variant = self._file_badge(path)
        badge = Gtk.Label(label=label_text)
        badge.add_css_class("file-badge")
        badge.add_css_class(f"file-badge-{variant}")
        badge.set_valign(Gtk.Align.CENTER)
        badge.set_halign(Gtk.Align.CENTER)

        title = Gtk.Label(label=Path(path).name)
        title.add_css_class("file-title")
        title.set_xalign(0)
        title.set_hexpand(True)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_max_width_chars(40)

        size = Gtk.Label(label=human_size(path))
        size.add_css_class("file-size")
        size.set_xalign(1)
        size.set_valign(Gtk.Align.CENTER)
        size.set_visible(bool(size.get_text()))

        row.append(badge)
        row.append(title)
        row.append(size)
        button.set_child(row)
        button._assistant_path = path
        button.connect("clicked", self._preview_file)
        return button

    def _file_message_card(self, paths: list[str]) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        card.add_css_class("response-card")
        card.add_css_class("file-list-card")

        heading_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        heading_row.add_css_class("file-list-heading")
        heading = Gtk.Label(label="Files")
        heading.add_css_class("card-heading")
        heading.set_xalign(0)
        count = Gtk.Label(label=str(len(paths)))
        count.add_css_class("file-count")
        count.set_valign(Gtk.Align.CENTER)
        heading_row.append(heading)
        heading_row.append(count)
        card.append(heading_row)

        grouped: dict[str, list[str]] = {}
        for path in paths:
            grouped.setdefault(str(Path(path).parent), []).append(path)

        for parent, group_paths in grouped.items():
            group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            group.add_css_class("file-group")
            group_heading = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            group_heading.add_css_class("file-group-heading")
            folder_icon = Gtk.Image.new_from_icon_name("folder-symbolic")
            folder_icon.set_pixel_size(12)
            folder_icon.add_css_class("file-group-icon")
            folder_icon.set_valign(Gtk.Align.CENTER)
            path_label = Gtk.Label(label=relative_path(parent))
            path_label.add_css_class("file-group-path")
            path_label.set_xalign(0)
            path_label.set_hexpand(True)
            path_label.set_ellipsize(Pango.EllipsizeMode.END)
            path_label.set_max_width_chars(54)
            path_label.set_tooltip_text(parent)
            group_heading.append(folder_icon)
            group_heading.append(path_label)
            group.append(group_heading)
            for path in group_paths:
                group.append(self._file_row(path))
            card.append(group)
        return card

    def _image_message_card(self, message: dict) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("response-card")
        query = str(message.get("query", ""))
        heading = Gtk.Label(label=f"Web image search · {query}")
        heading.add_css_class("card-heading")
        heading.set_xalign(0)
        card.append(heading)
        grid = Gtk.Grid()
        grid.add_css_class("image-grid")
        grid.set_column_spacing(4)
        grid.set_row_spacing(4)
        items = message.get("items") or []
        for index, item in enumerate(items[:8]):
            button = Gtk.Button()
            button.add_css_class("image-tile")
            button.set_can_focus(False)
            path = item.get("thumb_path", "")
            if path and Path(path).is_file():
                try:
                    picture = Gtk.Picture.new_for_file(Gio.File.new_for_path(path))
                    picture.set_content_fit(Gtk.ContentFit.COVER)
                    picture.set_can_shrink(True)
                    picture.set_size_request(85, 60)
                    picture.set_halign(Gtk.Align.CENTER)
                    button.set_child(picture)
                except Exception:
                    button.set_child(Gtk.Label(label=""))
            else:
                button.set_child(Gtk.Label(label=""))
            button.set_tooltip_text(item.get("image", ""))
            button._assistant_url = item.get("image", "")
            button.connect("clicked", self._open_image)
            grid.attach(button, index % 4, index // 4, 1, 1)
        card.append(grid)
        search_url = message.get("search_url", "")
        if search_url:
            more = Gtk.Button()
            more.add_css_class("link-row")
            more.set_can_focus(False)
            more_label = Gtk.Label(label="See more images in browser")
            more_label.add_css_class("link-title")
            more_label.set_xalign(0)
            more.set_child(more_label)
            more._assistant_url = search_url
            more.connect("clicked", self._open_image)
            card.append(more)
        return card

    def _open_image(self, button: Gtk.Button) -> None:
        url = getattr(button, "_assistant_url", "")
        if not url:
            return
        try:
            subprocess.Popen(
                ["xdg-open", url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            pass

    def _folder_message_card(self, paths: list[str]) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        card.add_css_class("response-card")
        heading = Gtk.Label(label=f"Folders · {len(paths)}")
        heading.add_css_class("card-heading")
        heading.set_xalign(0)
        card.append(heading)
        for path in paths:
            button = Gtk.Button()
            button.add_css_class("link-row")
            button.set_can_focus(False)
            row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            title = Gtk.Label(label=Path(path).name or path)
            title.add_css_class("link-title")
            title.set_xalign(0)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            sub = Gtk.Label(label=relative_path(path))
            sub.add_css_class("link-sub")
            sub.set_xalign(0)
            sub.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(title)
            row.append(sub)
            button.set_child(row)
            button._assistant_path = path
            button.connect("clicked", self._open_folder)
            card.append(button)
        return card

    def _open_folder(self, button: Gtk.Button) -> None:
        path = getattr(button, "_assistant_path", "")
        if path:
            self._open_folder_and_close(path)

    def _open_folder_and_close(self, path: str) -> None:
        try:
            subprocess.Popen(
                ["xdg-open", path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as exc:
            self._append({"role": "assistant", "kind": "text", "text": f"Could not open folder: {exc}"})
            return
        GLib.timeout_add(180, self._quit_after_action)

    def _app_message_card(self, apps: list[AppEntry]) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        card.add_css_class("response-card")
        heading = Gtk.Label(label="Applications")
        heading.add_css_class("card-heading")
        heading.set_xalign(0)
        card.append(heading)
        for app in apps:
            button = Gtk.Button()
            button.add_css_class("link-row")
            button.set_can_focus(False)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            texts.set_hexpand(True)
            title = Gtk.Label(label=app.name)
            title.add_css_class("link-title")
            title.set_xalign(0)
            sub = Gtk.Label(label=app.generic or "Application")
            sub.add_css_class("link-sub")
            sub.set_xalign(0)
            texts.append(title)
            texts.append(sub)
            row.append(texts)
            button.set_child(row)
            button.connect("clicked", self._launch_app_clicked, app)
            card.append(button)
        return card

    @staticmethod
    def _icon_widget(icon_name: str = "", icon_path: str = "", size: int = 24) -> Gtk.Image:
        image = Gtk.Image()
        if icon_path and Path(icon_path).is_file():
            image.set_from_file(icon_path)
        elif icon_name:
            if Path(icon_name).is_file():
                image.set_from_file(icon_name)
            else:
                image.set_from_icon_name(icon_name)
        else:
            image.set_from_icon_name("application-x-executable")
        image.set_pixel_size(size)
        return image

    # ---- submit / routing ---------------------------------------------

    def _submit(self, text: str) -> None:
        self._suppress = True
        self.entry.set_text("")
        self._suppress = False
        self._set_view("conversation")
        self._append({
            "role": "user",
            "kind": "text",
            "text": text,
            "time": dt.datetime.now().strftime("%H:%M"),
        })
        self._route(text)

    def _route(self, original: str) -> None:
        q = original.strip()
        cmd = re.sub(r"^(?:帮我|帮忙|请|麻烦)\s*", "", q).strip()
        if not cmd:
            return

        cancel_match = re.match(r"^(?:取消这个任务|取消任务|取消)\s*[，,。.!！:：]?\s*(.*)$", cmd)
        if cancel_match:
            self._cancel_dsh_tasks()
            rest = cancel_match.group(1).strip()
            if not rest:
                return
            cmd = re.sub(r"^(?:帮我|帮忙|请|麻烦)\s*", "", rest).strip()
            if not cmd:
                return

        if cmd.lower() in {"start", "开始", "开始吧", "help", "帮助", "commands", "菜单"}:
            self._start_response()
            return

        folder_term = self._parse_folder_command(cmd)
        if folder_term is not None:
            matches = folder_search(folder_term) if folder_term else [str(HOME)]
            if not matches:
                self._append({"role": "assistant", "kind": "text", "text": f"No folder found for “{folder_term}”."})
            elif len(matches) == 1:
                self._open_folder_and_close(matches[0])
            else:
                self._append({"role": "assistant", "kind": "folders", "folders": matches})
            return

        text_term = self._parse_text_command(cmd)
        if text_term is not None:
            self._text_response(text_term)
            return

        todo_cmd = parse_todo_command(cmd)
        if todo_cmd:
            kind, payload = todo_cmd
            if kind == "list":
                self._append({"role": "assistant", "kind": "todo", "tasks": load_todos()})
            else:
                try:
                    task = add_todo(payload)
                    self._append({
                        "role": "assistant",
                        "kind": "text",
                        "text": f"Added to todo.md: {task['date']} · {task['text']}",
                    })
                    self._append({"role": "assistant", "kind": "todo", "tasks": load_todos()})
                except Exception as exc:
                    self._append({"role": "assistant", "kind": "text", "text": f"Could not add task: {exc}"})
            return

        weather_term = parse_weather_command(cmd)
        if weather_term is not False:
            self._weather_response()
            return

        wallpaper_term = self._parse_wallpaper_command(cmd)
        if wallpaper_term is not None:
            self._image_response(wallpaper_term)
            return

        image_term = self._parse_image_command(cmd)
        if image_term is not None:
            self._image_response(image_term)
            return

        file_term = self._parse_file_command(cmd)
        if file_term is not None:
            self._file_response(file_term)
            return

        app_term = self._parse_app_command(cmd)
        if app_term is not None:
            self._app_response(app_term)
            return

        exact_app = self._exact_app(cmd)
        if exact_app is not None:
            self._launch_app_and_close(exact_app)
            return

        folder_matches = folder_direct_matches(cmd)
        if folder_matches:
            if len(folder_matches) == 1:
                self._open_folder_and_close(folder_matches[0])
            else:
                self._append({"role": "assistant", "kind": "folders", "folders": folder_matches})
            return

        self._chat_response(cmd)

    # ---- local command parsers ----------------------------------------

    @staticmethod
    def _parse_text_command(q: str) -> str | None:
        q = q.strip()
        patterns = [
            r"^(?:文字搜索|文本搜索|搜索文字|搜索文本|搜内容|搜索内容|查找内容|内容搜索)\s*[:：]?\s*(.+)$",
            r"^(?:text\s*search|search\s+text|grep|rg)\s*[:：]?\s*(.+)$",
        ]
        for pat in patterns:
            m = re.match(pat, q, re.I)
            if m and m.group(1).strip():
                return m.group(1).strip()
        return None

    @staticmethod
    def _parse_wallpaper_command(q: str) -> str | None:
        q = q.strip()
        if not re.search(r"壁纸|wallpaper", q, re.I):
            return None
        subject = q
        for word in (
            "帮我", "帮忙", "请", "麻烦", "给我", "搜几张", "找几张", "搜索", "查找",
            "搜索", "搜", "找", "来几张", "来点", "来", "几张", "一些", "点",
            "不错的", "好看的", "高清的", "漂亮的", "4K", "4k", "壁纸", "wallpaper",
        ):
            subject = subject.replace(word, " ")
        subject = " ".join(subject.split())
        return f"{subject} 4K wallpaper" if subject else "4K wallpaper"

    @staticmethod
    def _parse_image_command(q: str) -> str | None:
        q = q.strip()
        patterns = [
            r"^(?:show me|find|search for|search|look for|get)\s+(?:some\s+)?(?:pictures?|images?|photos?|pics?)\s+(?:of|about)?\s*(.+)$",
            r"^(?:image|picture|photo)\s+(?:search|results?)\s+(?:for\s+|of\s+)?(.+)$",
            r"^(?:pictures?|images?|photos?|pics?)\s+(?:of|about)?\s*(.+)$",
            r"^(?:搜图|搜图片|图片搜索|图片|查找图片|找图片|搜索图片)\s*[:：]?\s*(.+)$",
            r"^(?:搜|搜索|查找|找)(?:一下)?\s*(.+?)\s*(?:的)?(?:图片|照片|图像)$",
            r"^(?:给我看|看看|来点|给我找)\s*(.+?)\s*(?:的)?(?:图片|照片|图像)$",
            r"^(.+?)\s*(?:的)?(?:图片|照片|图像)$",
        ]
        for pat in patterns:
            m = re.match(pat, q, re.I)
            if m and m.group(1).strip():
                return m.group(1).strip()
        return None

    @staticmethod
    def _parse_folder_command(q: str) -> str | None:
        m = re.match(
            r"^(?:open\s+folders?|open\s+dir(?:ectory)?|folders?|director(?:y|ies)|dir|cd|"
            r"打开文件夹|打开目录|进入文件夹|进入目录|文件夹|目录)\s*[:：]?\s*(.*)$",
            q.strip(),
            re.I,
        )
        return m.group(1).strip() if m else None

    @staticmethod
    def _parse_app_command(q: str) -> str | None:
        m = re.match(
            r"^(?:open|launch|start|app|application|应用|打开|启动)\s*(?:一下)?\s*(.+)$",
            q,
            re.I,
        )
        if m and m.group(1).strip():
            return m.group(1).strip()
        return None

    @staticmethod
    def _parse_file_command(q: str) -> str | None:
        if q.lower().startswith(("open file ", "打开文件 ")):
            return q.split(" ", 1)[1].strip()
        patterns = [
            r"^(?:文件搜索|文件查找|文件名搜索|搜文件|找文件|查找文件|搜索文件|file\s*search|search\s+files?|find\s+files?)\s*[:：]?\s*(.+)$",
            r"^(?:files|file)\s+(.+)$",
            r"^(?:find|search|locate|file|找|查找|搜索|文件)\s*(?:一下)?\s*(?:文件\s*)?(.+)$",
        ]
        for pat in patterns:
            m = re.match(pat, q, re.I)
            if m and m.group(1).strip():
                term = m.group(1).strip()
                if term.lower() not in {"file", "文件"}:
                    return term
        return None

    @staticmethod
    def _app_aliases(app: AppEntry) -> set[str]:
        aliases = {
            app.name,
            app.generic,
            app.desktop_id[:-8] if app.desktop_id.endswith(".desktop") else app.desktop_id,
        }
        return {alias.strip().lower() for alias in aliases if alias and alias.strip()}

    def _exact_app(self, q: str) -> AppEntry | None:
        ql = q.strip().lower()
        for app in self.apps:
            if ql in self._app_aliases(app):
                return app
        return None

    def _app_matches(self, term: str) -> list[tuple[int, AppEntry]]:
        matches: list[tuple[int, AppEntry]] = []
        for app in self.apps:
            score = max(fuzzy_score(term, alias) for alias in self._app_aliases(app))
            if score:
                matches.append((score, app))
        matches.sort(key=lambda item: (-item[0], item[1].name.lower()))
        return matches

    # ---- async local responses ----------------------------------------

    def _text_response(self, term: str) -> None:
        pending = {
            "role": "assistant",
            "kind": "thinking",
            "text": f"Searching text for “{term}”…",
            "pending": True,
        }
        self._append(pending)

        def worker() -> None:
            results = text_search(term)
            GLib.idle_add(self._text_done, pending, term, results)

        threading.Thread(target=worker, daemon=True).start()

    def _text_done(self, pending: dict, term: str, results: list[dict]) -> bool:
        if results:
            self._replace_message(pending, [{
                "role": "assistant",
                "kind": "texts",
                "query": term,
                "results": results,
            }])
        else:
            self._replace_message(pending, [{
                "role": "assistant",
                "kind": "text",
                "text": f"No matching text found for “{term}”.",
            }])
        return False

    def _start_response(self) -> None:
        user = os.environ.get("USER", "")
        now = dt.datetime.now()
        self._append({
            "role": "assistant",
            "kind": "start",
            "user": user,
            "date": now.strftime("%A · %d %B %Y · %H:%M"),
            "subtitle": "Weather · tasks · files · apps · local shell",
        })
        self._weather_response()
        self._append({"role": "assistant", "kind": "todo", "tasks": load_todos()})
        self._append({"role": "assistant", "kind": "text", "text": self._welcome_text()})

    def _welcome_text(self) -> str:
        return (
            "Commands:\n"
            "Text search: text search <query> / 文字搜索 <关键词>\n"
            "Weather: weather / 天气\n"
            "Todo list: todo / 待办\n"
            "Add todo: todo add <task> / 任务计划 <日期> <任务>\n"
            "File search (all disks): files <query> / 文件搜索 <关键词> / 找文件 <关键词>\n"
            "Image search: show me pictures of <query> / 图片 <关键词>\n"
            "Wallpaper: wallpaper / 壁纸 / 4K壁纸\n"
            "Folder: folder <name> / 文件夹 <名称> / 直接输入文件夹名\n"
            "Open app: open <app> / 打开 <应用>\n"
            "Chat: anything else\n"
            "Local shell: just ask, e.g. update archlinux / 运行命令\n"
            "Help: start / help / 开始"
        )

    def _image_response(self, query: str) -> None:
        pending = {
            "role": "assistant",
            "kind": "thinking",
            "text": f"Searching web images for “{query}”…",
            "pending": True,
        }
        self._append(pending)

        def worker() -> None:
            items = image_search(query)
            GLib.idle_add(self._image_done, pending, query, items)

        threading.Thread(target=worker, daemon=True).start()

    def _image_done(self, pending: dict, query: str, items: list[dict]) -> bool:
        if not items:
            self._replace_message(pending, [{
                "role": "assistant",
                "kind": "text",
                "text": f"I couldn't find images for “{query}”.",
            }])
            return False
        self._replace_message(pending, [
            {
                "role": "assistant",
                "kind": "text",
                "text": f"Here are some images of “{query}” I found on the web:",
            },
            {
                "role": "assistant",
                "kind": "images",
                "query": query,
                "items": items,
                "search_url": items[0].get("search_url", ""),
            },
        ])
        return False

    def _weather_response(self) -> None:
        pending = {
            "role": "assistant",
            "kind": "thinking",
            "text": "Checking Waybar weather…",
            "pending": True,
        }
        self._append(pending)

        def worker() -> None:
            data = fetch_weather()
            GLib.idle_add(self._weather_done, pending, data)

        threading.Thread(target=worker, daemon=True).start()

    def _weather_done(self, pending: dict, data: dict) -> bool:
        self._replace_message(pending, [{
            "role": "assistant",
            "kind": "weather",
            "data": data,
        }])
        return False

    def _file_response(self, term: str) -> None:
        pending = {
            "role": "assistant",
            "kind": "thinking",
            "text": "Searching files…",
            "pending": True,
        }
        self._append(pending)

        def worker() -> None:
            paths = file_search(term)
            GLib.idle_add(self._file_done, pending, term, paths)

        threading.Thread(target=worker, daemon=True).start()

    def _file_done(self, pending: dict, term: str, paths: list[str]) -> bool:
        if paths:
            self._replace_message(pending, [{
                "role": "assistant",
                "kind": "files",
                "paths": paths,
            }])
        else:
            self._replace_message(pending, [{
                "role": "assistant",
                "kind": "text",
                "text": f"No files found for “{term}”.",
            }])
        return False

    def _app_response(self, term: str) -> None:
        matches = self._app_matches(term)
        if not matches:
            self._append({
                "role": "assistant",
                "kind": "text",
                "text": f"I couldn't find an application matching “{term}”.",
            })
            return
        strong = matches[0][0] >= 80 and (len(matches) == 1 or matches[1][0] < matches[0][0])
        if len(matches) == 1 or matches[0][0] == 100 or strong:
            self._launch_app_and_close(matches[0][1])
            return
        self._append({
            "role": "assistant",
            "kind": "apps",
            "apps": [app for _score, app in matches[:6]],
        })

    def _quit_after_action(self) -> bool:
        self._cleanup_dsh_tasks()
        app = self.get_application()
        if app is not None:
            app.quit()
        else:
            self.close()
        return False

    def _launch_app_and_close(self, app: AppEntry) -> None:
        launch_app(app)
        GLib.timeout_add(180, self._quit_after_action)

    def _launch_app_clicked(self, _button: Gtk.Button, app: AppEntry) -> None:
        self._launch_app_and_close(app)

    def _open_file(self, button: Gtk.Button) -> None:
        # The path is stored on the row's button via a hidden closure-free
        # lookup; each file button is connected through _file_message_card.
        path = getattr(button, "_assistant_path", "")
        if path:
            self._open_path(path)

    def _open_path(self, path: str) -> None:
        try:
            subprocess.Popen(
                ["xdg-open", path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            pass
        GLib.timeout_add(180, self.close)

    def _preview_file(self, button: Gtk.Button) -> None:
        path = getattr(button, "_assistant_path", "")
        if not path:
            return
        if self._preview_window is None:
            self._preview_window = FilePreviewWindow(self.get_application(), self._preview_open)
        self._preview_window.show_file(path)

    def _preview_open(self, path: str) -> None:
        self._close_preview()
        self._open_path(path)

    def _close_preview(self) -> None:
        if self._preview_window is not None:
            try:
                self._preview_window.close()
            except Exception:
                pass
            self._preview_window = None

    # ---- DSH chat ------------------------------------------------------

    def _chat_response(self, q: str) -> None:
        prompt = q.strip()
        if prompt.startswith("?"):
            prompt = prompt[1:].strip()
        m = re.match(r"^(?:chat|聊天)\s+(.+)$", prompt, re.I)
        if m:
            prompt = m.group(1).strip()
        if not prompt:
            prompt = q.strip()

        # A new request supersedes any local API/command work already running.
        self._cancel_dsh_tasks()
        pending = {
            "role": "assistant",
            "kind": "thinking",
            "text": "Thinking…",
            "pending": True,
        }
        self._append(pending)
        cancel_event = threading.Event()
        self._api_cancel_event = cancel_event
        history = list(self._api_history[-16:])
        threading.Thread(
            target=self._api_worker,
            args=(prompt, pending, cancel_event, history),
            daemon=True,
        ).start()

    def _api_system_message(self) -> dict:
        now = dt.datetime.now().astimezone().strftime("%A %Y-%m-%d %H:%M %Z")
        return {
            "role": "system",
            "content": (
                f"You are the local desktop assistant on the user's Arch Linux machine (Niri/Wayland), "
                f"at {now}. Home: {HOME}. The user's shell is fish, but the bash tool runs commands with bash.\n\n"
                "You have a bash tool that runs commands on the user's local machine as the current user. "
                "Use it to inspect or change files, processes, packages, and system settings instead of only "
                "telling the user what to run. The assistant conversation streams the command output and "
                "progress back to the user while the command runs.\n\n"
                "For commands that need root privileges, use `pkexec <command>` (for example "
                "`pkexec pacman -Syu`). Never use sudo: there is no TTY and sudo will fail with a password prompt. "
                "A polkit authentication dialog may appear.\n\n"
                "If the user asks you to update the system, run `pkexec pacman -Syu` and report the result. "
                "There is no TTY, so use `--noconfirm` with pacman when it needs confirmation. Do not pipe "
                "long-running or update output through tail/head or redirect it: the assistant streams output "
                "live to the conversation. "
                "Do not claim a command succeeded without using the tool. Keep answers concise and use the "
                "user's language. Before destructive commands (for example removing important data or "
                "shutting down), ask the user for confirmation first; do not run those automatically."
            ),
        }

    def _remember_api_exchange(self, prompt: str, final: str) -> None:
        self._api_history.append({"role": "user", "content": prompt})
        self._api_history.append({"role": "assistant", "content": final})
        if len(self._api_history) > 20:
            self._api_history = self._api_history[-20:]

    def _deepseek_request(self, messages: list[dict]) -> dict:
        key = deepseek_api_key()
        if not key:
            raise RuntimeError(f"DEEPSEEK_API_KEY not found in {SECRETS_FILE}")
        payload = {
            "model": self.api_model,
            "messages": messages,
            "tools": API_TOOLS,
            "tool_choice": "auto",
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        try:
            response = requests.post(
                API_ENDPOINT, json=payload, headers=headers, timeout=(15, 600)
            )
        except requests.RequestException as exc:
            raise RuntimeError(f"network error: {exc}") from exc
        if response.status_code >= 400:
            detail = ""
            try:
                body = response.json()
                detail = str((body.get("error") or {}).get("message") or body)[:500]
            except Exception:
                detail = response.text[:500]
            raise RuntimeError(f"HTTP {response.status_code}: {detail}")
        try:
            data = response.json()
            return data["choices"][0]["message"]
        except Exception as exc:
            raise RuntimeError(f"unexpected API response: {exc}") from exc

    def _api_worker(
        self,
        prompt: str,
        pending: dict,
        cancel_event: threading.Event,
        history: list[dict],
    ) -> None:
        working = pending
        conversation = list(history) + [{"role": "user", "content": prompt}]
        try:
            for _round in range(MAX_TOOL_ROUNDS + 1):
                if cancel_event.is_set():
                    return
                message = self._deepseek_request([self._api_system_message()] + conversation)
                content = str(message.get("content") or "").strip()
                tool_calls = message.get("tool_calls") or []
                if not tool_calls:
                    if cancel_event.is_set():
                        return
                    final = content or "(empty response)"
                    self._remember_api_exchange(prompt, final)
                    GLib.idle_add(self._replace_message, working, [{
                        "role": "assistant",
                        "kind": "text",
                        "text": final,
                    }])
                    return

                conversation.append({
                    "role": "assistant",
                    "content": content,
                    "tool_calls": tool_calls,
                })
                for call in tool_calls:
                    if cancel_event.is_set():
                        return
                    function = call.get("function") or {}
                    name = str(function.get("name") or "")
                    raw_args = function.get("arguments") or "{}"
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    except Exception:
                        args = {}
                    command = str(args.get("command") or "").strip()
                    timeout = args.get("timeout", DEFAULT_COMMAND_TIMEOUT)
                    try:
                        timeout = max(5, min(1800, int(timeout)))
                    except Exception:
                        timeout = DEFAULT_COMMAND_TIMEOUT

                    command_message = {
                        "role": "assistant",
                        "kind": "text",
                        "text": f"$ {command or '(empty command)'}\nRunning…",
                        "pending": True,
                    }
                    GLib.idle_add(self._replace_message, working, [command_message])

                    if name == "bash" and command:
                        result = self._run_local_command(
                            command, command_message, cancel_event, timeout
                        )
                    elif name != "bash":
                        result = f"Unknown tool: {name}"
                        GLib.idle_add(
                            self._update_command_message,
                            command_message,
                            f"Unknown tool: {name}",
                        )
                    else:
                        result = "No command was provided to the bash tool."
                        GLib.idle_add(
                            self._update_command_message,
                            command_message,
                            f"$ (empty command)\n{result}",
                        )

                    if cancel_event.is_set():
                        return
                    conversation.append({
                        "role": "tool",
                        "tool_call_id": str(call.get("id") or ""),
                        "content": result[-16000:],
                    })
                    working = {
                        "role": "assistant",
                        "kind": "thinking",
                        "text": "Thinking…",
                        "pending": True,
                    }
                    GLib.idle_add(self._append, working)

            if not cancel_event.is_set():
                final = "Stopped after reaching the local command limit."
                self._remember_api_exchange(prompt, final)
                GLib.idle_add(self._replace_message, working, [{
                    "role": "assistant",
                    "kind": "text",
                    "text": final,
                }])
        except Exception as exc:
            if cancel_event.is_set():
                return
            print(f"assistant api error: {exc}", file=sys.stderr)
            GLib.idle_add(self._replace_message, working, [{
                "role": "assistant",
                "kind": "text",
                "text": f"DeepSeek request failed: {exc}",
            }])

    @staticmethod
    def _normalise_command(command: str) -> str:
        command = command.strip()
        # pkexec uses the desktop polkit agent, which can prompt for a password
        # without a terminal; sudo cannot prompt here.
        match = re.match(r"^sudo\s+(?!--)(.+)$", command, re.S)
        if match:
            command = "pkexec " + match.group(1)
        return command

    @staticmethod
    def _unsafe_command(command: str) -> bool:
        patterns = (
            r"\brm\s+-[A-Za-z]*r[A-Za-z]*f[A-Za-z]*\s+(?:--no-preserve-root\s+)?(?:/|/\*|~|~/|\$HOME|\*)(?:\s|$|[;&|])",
            r"\brm\s+-[A-Za-z]*f[A-Za-z]*r[A-Za-z]*\s+(?:--no-preserve-root\s+)?(?:/|/\*|~|~/|\$HOME|\*)(?:\s|$|[;&|])",
            r"\bmkfs(?:\.[A-Za-z0-9]+)?\b",
            r"\bdd\b[^\n;&|]*\bof=/dev/",
            r"\b(?:shutdown|reboot|poweroff|halt)\b",
            r"\bsystemctl\s+(?:poweroff|reboot|halt)\b",
            r":\(\)\s*\{",
        )
        return any(re.search(pattern, command) for pattern in patterns)

    def _update_command_message(self, message: dict, text: str) -> bool:
        if self._cleanup_done or message.get("cancelled"):
            return False
        message["text"] = text
        self._render_transcript()
        return False

    def _run_local_command(
        self,
        command: str,
        message: dict,
        cancel_event: threading.Event,
        timeout: int = DEFAULT_COMMAND_TIMEOUT,
    ) -> str:
        command = self._normalise_command(command)
        if not command:
            return "No command was provided."
        if self._unsafe_command(command):
            result = (
                "Command refused by the assistant safety guard because it looks "
                "destructive or system-level. Ask the user to run it manually if intended."
            )
            GLib.idle_add(
                self._update_command_message,
                message,
                f"$ {command}\n{result}",
            )
            return result

        env = os.environ.copy()
        env.update({
            "TERM": "dumb",
            "NO_COLOR": "1",
            "CLICOLOR": "0",
            "PAGER": "cat",
            "GIT_PAGER": "cat",
            "SYSTEMD_PAGER": "cat",
        })
        try:
            proc = subprocess.Popen(
                ["/bin/bash", "-lc", command],
                cwd=str(HOME),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=env,
                preexec_fn=os.setsid,
            )
        except Exception as exc:
            result = f"Could not start command: {exc}"
            GLib.idle_add(self._update_command_message, message, f"$ {command}\n{result}")
            return result

        self._command_proc = proc
        output: list[str] = []
        output_lock = threading.Lock()
        started = time.monotonic()
        last_update = [0.0]

        def current_output() -> str:
            with output_lock:
                return "".join(output)

        def display_text(label: str | None = None) -> str:
            raw = current_output()
            if len(raw) > 12000:
                raw = "…\n" + raw[-12000:]
            lines = [f"$ {command}"]
            if raw.strip():
                lines.append(raw.rstrip())
            if label is None:
                lines.append(f"[running {time.monotonic() - started:.0f}s…]")
            else:
                lines.append(label)
            return "\n".join(lines)

        def queue_update(label: str | None = None) -> None:
            GLib.idle_add(self._update_command_message, message, display_text(label))

        def pump() -> None:
            try:
                for line in proc.stdout:
                    with output_lock:
                        output.append(line)
                    now = time.monotonic()
                    if now - last_update[0] >= 0.15:
                        last_update[0] = now
                        queue_update()
            except Exception:
                pass

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()

        timed_out = False
        cancelled = False
        last_emit = time.monotonic()
        while True:
            if cancel_event.is_set():
                cancelled = True
                self._terminate_command()
                break
            try:
                proc.wait(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                now = time.monotonic()
                if now - started > timeout:
                    timed_out = True
                    self._terminate_command()
                    break
                if now - last_emit >= 0.5:
                    last_emit = now
                    queue_update()

        try:
            reader.join(timeout=2.0)
        except Exception:
            pass
        if self._command_proc is proc:
            self._command_proc = None

        raw = current_output()
        duration = time.monotonic() - started
        exit_code = proc.returncode
        if cancelled:
            result = "Command cancelled."
            return result
        if timed_out:
            label = f"[timed out after {timeout}s · {duration:.1f}s]"
            result = f"exit code: {exit_code}\ncommand timed out after {timeout}s\n{raw}"
        else:
            label = f"[exit {exit_code} · {duration:.1f}s]"
            result = f"exit code: {exit_code}\n{raw}"
        GLib.idle_add(self._update_command_message, message, display_text(label))
        return result[-16000:]

    def _poll_dsh(self) -> bool:
        return True


class FilePreviewWindow(Gtk.Window):
    """Small Quick-Look style preview placed to the left of the assistant."""

    WIDTH = 440
    HEIGHT = 560
    RIGHT_MARGIN = 328 + AssistantWindow.WIDTH + 12
    IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".avif"}
    TEXT_SUFFIXES = {
        ".txt", ".md", ".markdown", ".rst", ".log", ".json", ".yaml", ".yml",
        ".toml", ".ini", ".conf", ".cfg", ".py", ".sh", ".bash", ".zsh", ".fish",
        ".js", ".ts", ".tsx", ".jsx", ".css", ".scss", ".html", ".htm", ".xml",
        ".csv", ".tsv", ".c", ".h", ".cpp", ".hpp", ".rs", ".go", ".java",
    }

    def __init__(self, app, on_open):
        super().__init__(application=app)
        self._on_open = on_open
        self._path = ""
        self.set_decorated(False)
        self.set_title("File preview")
        self.add_css_class("preview-window")
        self._build_ui()
        self._setup_layer()
        key = Gtk.EventControllerKey.new()
        key.connect("key-pressed", self._on_key)
        self.add_controller(key)
        self.set_visible(False)

    def _build_ui(self) -> None:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        card.add_css_class("preview-card")
        card.set_overflow(Gtk.Overflow.HIDDEN)
        card.set_hexpand(True)
        card.set_vexpand(True)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("preview-header")
        self.badge = Gtk.Label()
        self.badge.add_css_class("file-badge")
        self.badge.set_valign(Gtk.Align.CENTER)
        self.badge.set_halign(Gtk.Align.CENTER)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        title_box.set_hexpand(True)
        self.title_label = Gtk.Label()
        self.title_label.add_css_class("preview-title")
        self.title_label.set_xalign(0)
        self.title_label.set_hexpand(True)
        self.title_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.sub_label = Gtk.Label()
        self.sub_label.add_css_class("preview-sub")
        self.sub_label.set_xalign(0)
        self.sub_label.set_hexpand(True)
        self.sub_label.set_ellipsize(Pango.EllipsizeMode.END)
        title_box.append(self.title_label)
        title_box.append(self.sub_label)
        close = Gtk.Button(label="✕")
        close.add_css_class("preview-close")
        close.set_can_focus(False)
        close.set_valign(Gtk.Align.START)
        close.connect("clicked", lambda *_: self.hide())
        header.append(self.badge)
        header.append(title_box)
        header.append(close)

        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.body.add_css_class("preview-body")
        self.body.set_hexpand(True)
        self.body.set_vexpand(True)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        footer.add_css_class("preview-footer")
        self.path_label = Gtk.Label()
        self.path_label.add_css_class("preview-path")
        self.path_label.set_xalign(0)
        self.path_label.set_hexpand(True)
        self.path_label.set_ellipsize(Pango.EllipsizeMode.END)
        open_btn = Gtk.Button(label="Open")
        open_btn.add_css_class("preview-open")
        open_btn.set_can_focus(False)
        open_btn.connect("clicked", self._open_clicked)
        footer.append(self.path_label)
        footer.append(open_btn)

        card.append(header)
        card.append(self.body)
        card.append(footer)
        self.set_child(card)

    def _setup_layer(self) -> None:
        LayerShell.init_for_window(self)
        LayerShell.set_namespace(self, "assistant-preview")
        LayerShell.set_layer(self, LayerShell.Layer.OVERLAY)
        LayerShell.set_keyboard_mode(self, LayerShell.KeyboardMode.ON_DEMAND)
        display = Gdk.Display.get_default()
        if display is not None:
            try:
                LayerShell.set_monitor(self, display.get_monitors().get_item(0))
            except Exception:
                pass
        self.set_default_size(self.WIDTH, self.HEIGHT)
        LayerShell.set_anchor(self, LayerShell.Edge.TOP, True)
        LayerShell.set_anchor(self, LayerShell.Edge.RIGHT, True)
        LayerShell.set_margin(self, LayerShell.Edge.TOP, 24)
        LayerShell.set_margin(self, LayerShell.Edge.RIGHT, self.RIGHT_MARGIN)

    def _on_key(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def _open_clicked(self, *_args) -> None:
        if self._path and self._on_open:
            self._on_open(self._path)

    @staticmethod
    def _clear_box(box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child is not None:
            box.remove(child)
            child = box.get_first_child()

    def _text_scroller(self, text: str) -> Gtk.ScrolledWindow:
        label = Gtk.Label(label=text)
        label.add_css_class("preview-text")
        label.set_xalign(0)
        label.set_yalign(0)
        label.set_wrap(True)
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_selectable(True)
        label.set_hexpand(True)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.set_hexpand(True)
        scroller.set_vexpand(True)
        scroller.set_child(label)
        return scroller

    def _picture_for_file(self, path: str) -> Gtk.Picture:
        picture = Gtk.Picture.new_for_file(Gio.File.new_for_path(path))
        picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        picture.set_can_shrink(True)
        picture.set_hexpand(True)
        picture.set_vexpand(True)
        return picture

    @staticmethod
    def _archive_preview(path: Path) -> tuple[list[str], Gdk.Texture | None]:
        names: list[str] = []
        cover: Gdk.Texture | None = None
        try:
            if zipfile.is_zipfile(path):
                with zipfile.ZipFile(path) as archive:
                    infos = archive.infolist()
                    names = [info.filename for info in infos if not info.is_dir()]
                    for info in infos:
                        if info.is_dir() or Path(info.filename).suffix.lower() not in FilePreviewWindow.IMAGE_SUFFIXES:
                            continue
                        if info.file_size > 20 * 1024 * 1024:
                            continue
                        try:
                            data = archive.read(info)
                            cover = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
                        except Exception:
                            cover = None
                        break
            elif tarfile.is_tarfile(path):
                with tarfile.open(path, "r:*") as archive:
                    names = [member.name for member in archive.getmembers() if member.isfile()]
        except Exception:
            return [], None
        return names, cover

    def show_file(self, path: str) -> None:
        self._path = path
        p = Path(path)
        label, variant = AssistantWindow._file_badge(path)
        for name in ("archive", "image", "audio", "video", "document", "text", "other"):
            self.badge.remove_css_class(f"file-badge-{name}")
        self.badge.set_label(label)
        self.badge.add_css_class(f"file-badge-{variant}")
        self.title_label.set_label(p.name or path)
        self.title_label.set_tooltip_text(path)
        self.path_label.set_label(relative_path(path))
        self.path_label.set_tooltip_text(path)
        self.sub_label.set_label(human_size(path))

        self._clear_box(self.body)
        if not p.exists() or not p.is_file():
            self._body_note("File not found.")
            self.present()
            return

        suffix = p.suffix.lower()
        if suffix in self.IMAGE_SUFFIXES:
            self.body.append(self._picture_for_file(str(p)))
        elif suffix in self.TEXT_SUFFIXES:
            try:
                raw = p.read_bytes()[:200_000]
                if b"\x00" in raw[:4096]:
                    self._body_note("Binary file; no text preview.")
                else:
                    self.body.append(self._text_scroller(raw.decode("utf-8", "replace")))
            except Exception as exc:
                self._body_note(f"Could not read preview: {exc}")
        elif zipfile.is_zipfile(str(p)) or tarfile.is_tarfile(str(p)):
            names, cover = self._archive_preview(p)
            if cover is not None:
                picture = Gtk.Picture.new_for_paintable(cover)
                picture.set_content_fit(Gtk.ContentFit.CONTAIN)
                picture.set_can_shrink(True)
                picture.set_hexpand(True)
                picture.set_vexpand(True)
                self.body.append(picture)
            elif names:
                listing = "\n".join(names[:300])
                if len(names) > 300:
                    listing += f"\n… {len(names) - 300} more entries"
                self.body.append(self._text_scroller(listing))
            else:
                self._body_note("No readable entries in this archive.")
            if names:
                self.sub_label.set_label(f"{len(names)} entries · {human_size(path)}")
        else:
            self._body_note("No inline preview for this file type. Use Open.")
        self.present()

    def _body_note(self, text: str) -> None:
        label = Gtk.Label(label=text)
        label.add_css_class("preview-note")
        label.set_xalign(0)
        label.set_yalign(0)
        label.set_wrap(True)
        label.set_hexpand(True)
        label.set_vexpand(True)
        self.body.append(label)


class AssistantApplication(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="io.github.assistant.Assistant")
        self.window: AssistantWindow | None = None
        self._css_provider = None
        self._css_signature = (0, 0)

    def do_activate(self) -> None:
        if self.window is not None:
            self.window.present()
            self.window.entry.grab_focus()
            return
        self._load_css()
        self.window = AssistantWindow(self)
        self.window.present()
        GLib.timeout_add(100, self.window._grab_focus)

    def _load_css(self) -> None:
        css = CONFIG_DIR / "assistant.css"
        if not css.exists():
            return
        self._css_provider = Gtk.CssProvider()
        self._css_signature = self._theme_signature()
        try:
            self._css_provider.load_from_data(self._combined_css().encode("utf-8"))
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display, self._css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )
            GLib.timeout_add(2000, self._watch_theme)
        except Exception as exc:
            print(f"assistant css: {exc}", file=sys.stderr)

    def _combined_css(self) -> str:
        palette = HOME / ".config/niri/waybar/colors.css"
        assistant = CONFIG_DIR / "assistant.css"
        parts = []
        if palette.exists():
            parts.append(palette.read_text(encoding="utf-8", errors="replace"))
        parts.append(assistant.read_text(encoding="utf-8", errors="replace"))
        return "\n".join(parts)

    @staticmethod
    def _theme_signature() -> tuple[int, int]:
        palette = HOME / ".config/niri/waybar/colors.css"
        assistant = CONFIG_DIR / "assistant.css"
        def mtime(path: Path) -> int:
            try:
                return path.stat().st_mtime_ns
            except Exception:
                return 0
        return (mtime(palette), mtime(assistant))

    def _watch_theme(self) -> bool:
        signature = self._theme_signature()
        if signature == self._css_signature:
            return True
        self._css_signature = signature
        try:
            provider = Gtk.CssProvider()
            provider.load_from_data(self._combined_css().encode("utf-8"))
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )
                old = getattr(self, "_css_provider", None)
                if old is not None:
                    Gtk.StyleContext.remove_provider_for_display(display, old)
            self._css_provider = provider
            window = getattr(self, "window", None)
            if window is not None:
                window.waveform_palette = read_waybar_palette()
                window.waveform.queue_draw()
        except Exception as exc:
            print(f"assistant css reload: {exc}", file=sys.stderr)
        return True



if __name__ == "__main__":
    # Gtk must be initialized before checking Gdk displays; the Application
    # manages its own lifetime once run.
    app = AssistantApplication()
    app.run(None)
