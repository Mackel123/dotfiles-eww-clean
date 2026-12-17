#!/usr/bin/env python3
"""
Waybar Weather Module - Matugen CSS & Unified Nerd Font v3 Version

A high-performance, maintainable weather display module for Waybar.
Features Open-Meteo API integration with intelligent caching, Pango markup,
and comprehensive error handling.
"""

from __future__ import annotations

import calendar
import html
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Final, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


# ============================================================================
# CONFIGURATION & ICON PALETTE (Nerd Font v3 Material Design)
# ============================================================================

@dataclass(frozen=True)
class Config:
    """Immutable configuration container.

    Set these in ~/.config/niri/config.kdl (environment block) or your shell
    profile, then restart Waybar:

        WAYBAR_WEATHER_LAT   Your latitude  (e.g. 48.8566)
        WAYBAR_WEATHER_LON   Your longitude (e.g. 2.3522)
        WAYBAR_WEATHER_CITY  Label shown in the bar (e.g. Paris)
    """
    lat: float = float(os.environ.get("WAYBAR_WEATHER_LAT", "0.0"))
    lon: float = float(os.environ.get("WAYBAR_WEATHER_LON", "0.0"))
    display_name: str = os.environ.get("WAYBAR_WEATHER_CITY", "Weather")
    cache_timeout: int = 900  # 15 minutes
    cache_file: Path = Path.home() / ".cache" / "waybar_weather" / "data.json"
    matugen_css_file: Path = Path.home() / ".config/niri/waybar/colors.css"
    api_timeout: int = 10

    def __post_init__(self) -> None:
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class Icons:
    """Centralized Nerd Font v3 (nf-md-*) icon definitions."""
    # Weather conditions
    clear: str = "󰖙"          # nf-md-weather_sunny
    partly_cloudy: str = "󰖕"  # nf-md-weather_partly_cloudy
    cloudy: str = "󰖐"         # nf-md-weather_cloudy
    fog: str = "󰖑"            # nf-md-weather_fog
    drizzle: str = "󰖗"        # nf-md-weather_rainy
    rain: str = "󰖖"           # nf-md-weather_pouring
    snow: str = "󰖘"           # nf-md-weather_snowy
    snow_heavy: str = "󰼶"     # nf-md-weather_snowy_heavy
    thunderstorm: str = "󰖓"   # nf-md-weather_lightning
    hail: str = "󰖒"           # nf-md-weather_hail
    unknown: str = "󰼯"        # nf-md-weather_cloudy_alert

    # UI & Metrics
    location: str = "󰍎"       # nf-md-map_marker
    thermometer: str = "󰔏"    # nf-md-thermometer
    sunrise: str = "󰖜"        # nf-md-weather_sunset_up
    sunset: str = "󰖛"         # nf-md-weather_sunset_down
    humidity: str = "󰖎"       # nf-md-water_percent
    wind: str = "󰖝"           # nf-md-weather_windy
    uv: str = "󰓄"             # nf-md-white_balance_sunny / rays
    fire: str = "󰈸"           # nf-md-fire
    precip: str = "󰖗"         # nf-md-weather_rainy
    today: str = "󰃭"          # nf-md-calendar_today
    forecast: str = "󰃰"       # nf-md-calendar_week
    temp_min: str = "󰁅"       # nf-md-arrow_down
    temp_max: str = "󰁝"       # nf-md-arrow_up

    # Humidity descriptors
    hum_extreme_dry: str = "󰖙" # nf-md-weather_sunny
    hum_very_dry: str = "󱐋"    # nf-md-lightning_bolt
    hum_pleasant: str = "󰔱"    # nf-md-tree
    hum_perfect: str = "󰄬"     # nf-md-check
    hum_bit_humid: str = "󰖎"   # nf-md-water_percent
    hum_sticky: str = "󰌪"      # nf-md-leaf
    hum_humid: str = "󰖌"       # nf-md-water
    hum_sauna: str = "󰖍"       # nf-md-waves
    hum_underwater: str = "󰞍"  # nf-md-swim


def _resolve_ip_location() -> Optional[tuple[float, float, str]]:
    """Resolve coordinates from the public IP when no location env is set."""
    try:
        req = Request("https://ipinfo.io/json", headers={"User-Agent": "waybar-weather/1.0"})
        with urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        lat, lon = (float(x) for x in str(data.get("loc", "")).split(","))
        city = data.get("city") or "Weather"
        return lat, lon, city
    except Exception:
        return None


CONFIG: Config = Config()
if not os.environ.get("WAYBAR_WEATHER_LAT") or not os.environ.get("WAYBAR_WEATHER_LON"):
    _ip_location = _resolve_ip_location()
    if _ip_location is not None:
        CONFIG = Config(
            lat=_ip_location[0],
            lon=_ip_location[1],
            display_name=os.environ.get("WAYBAR_WEATHER_CITY", "Weather"),
        )
ICONS: Final = Icons()


# ============================================================================
# DATA MODELS
# ============================================================================

class SeverityLevel(Enum):
    """Standardized severity levels with associated colors."""
    LOW = ("green", 1)
    MODERATE = ("yellow", 2)
    HIGH = ("orange", 3)
    VERY_HIGH = ("red", 4)
    EXTREME = ("purple", 5)
    CATASTROPHIC = ("purple", 6)

    def __init__(self, color_key: str, rank: int) -> None:
        self.color_key = color_key
        self.rank = rank


@dataclass(frozen=True)
class WeatherCondition:
    """Immutable weather condition representation."""
    code: int
    icon: str
    description: str

    @classmethod
    def from_code(cls, code: int) -> WeatherCondition:
        """Factory method with safe fallback."""
        return WEATHER_MAP.get(code, cls(code, ICONS.unknown, "Unknown"))


@dataclass(frozen=True)
class WindInfo:
    """Wind data with derived properties."""
    speed_kph: float
    direction_deg: float

    @property
    def direction(self) -> str:
        """Calculate compass direction with bounds checking."""
        normalized = self.direction_deg % 360
        idx = int((normalized + 11.25) / 22.5) % 16
        return WIND_DIRECTIONS[idx]

    @property
    def arrow(self) -> str:
        """Get Nerd Font directional arrow for current wind direction."""
        return WIND_ARROWS.get(self.direction, "󰇘")

    @property
    def severity(self) -> SeverityLevel:
        """Calculate wind severity level."""
        speed = self.speed_kph
        thresholds = [
            (10, SeverityLevel.LOW),
            (20, SeverityLevel.LOW),
            (30, SeverityLevel.MODERATE),
            (40, SeverityLevel.MODERATE),
            (50, SeverityLevel.HIGH),
            (63, SeverityLevel.HIGH),
            (75, SeverityLevel.VERY_HIGH),
            (89, SeverityLevel.VERY_HIGH),
            (103, SeverityLevel.EXTREME),
        ]
        for threshold, level in thresholds:
            if speed < threshold:
                return level
        return SeverityLevel.CATASTROPHIC


@dataclass(frozen=True)
class CurrentWeather:
    """Current weather snapshot."""
    temp: float
    feels_like: float
    humidity: int
    wind: WindInfo
    uv_index: float
    condition: WeatherCondition
    precipitation: float

    @property
    def fire_danger(self) -> tuple[str, SeverityLevel]:
        """
        Calculate fire danger index.
        Formula: weighted combination of temp, wind, and inverse humidity.
        """
        if self.humidity > 70:
            return ("Low-Moderate", SeverityLevel.LOW)

        danger_score = (self.temp * 0.5) + (self.wind.speed_kph * 0.8) - (self.humidity * 0.5)

        thresholds = [
            (12, SeverityLevel.LOW),
            (24, SeverityLevel.HIGH),
            (38, SeverityLevel.VERY_HIGH),
            (50, SeverityLevel.EXTREME),
            (75, SeverityLevel.EXTREME),
        ]
        for threshold, level in thresholds:
            if danger_score < threshold:
                desc = level.name.replace("_", " ").title()
                return (desc, level)

        return ("Catastrophic", SeverityLevel.CATASTROPHIC)


# ============================================================================
# CONSTANTS & MAPPINGS
# ============================================================================

WEATHER_MAP: Final[dict[int, WeatherCondition]] = {
    0:  WeatherCondition(0,  ICONS.clear,         "Clear sky"),
    1:  WeatherCondition(1,  ICONS.partly_cloudy, "Mainly clear"),
    2:  WeatherCondition(2,  ICONS.partly_cloudy, "Partly cloudy"),
    3:  WeatherCondition(3,  ICONS.cloudy,        "Overcast"),
    45: WeatherCondition(45, ICONS.fog,           "Fog"),
    48: WeatherCondition(48, ICONS.fog,           "Depositing rime fog"),
    51: WeatherCondition(51, ICONS.drizzle,       "Light drizzle"),
    53: WeatherCondition(53, ICONS.drizzle,       "Moderate drizzle"),
    55: WeatherCondition(55, ICONS.drizzle,       "Dense drizzle"),
    56: WeatherCondition(56, ICONS.drizzle,       "Light freezing drizzle"),
    57: WeatherCondition(57, ICONS.drizzle,       "Dense freezing drizzle"),
    61: WeatherCondition(61, ICONS.drizzle,       "Slight rain"),
    63: WeatherCondition(63, ICONS.rain,          "Moderate rain"),
    65: WeatherCondition(65, ICONS.rain,          "Heavy rain"),
    66: WeatherCondition(66, ICONS.rain,          "Light freezing rain"),
    67: WeatherCondition(67, ICONS.rain,          "Heavy freezing rain"),
    71: WeatherCondition(71, ICONS.snow,          "Slight snowfall"),
    73: WeatherCondition(73, ICONS.snow,          "Moderate snowfall"),
    75: WeatherCondition(75, ICONS.snow_heavy,    "Heavy snowfall"),
    77: WeatherCondition(77, ICONS.snow,          "Snow grains"),
    80: WeatherCondition(80, ICONS.drizzle,       "Slight rain showers"),
    81: WeatherCondition(81, ICONS.rain,          "Moderate rain showers"),
    82: WeatherCondition(82, ICONS.rain,          "Violent rain showers"),
    85: WeatherCondition(85, ICONS.snow,          "Slight snow showers"),
    86: WeatherCondition(86, ICONS.snow_heavy,    "Heavy snow showers"),
    95: WeatherCondition(95, ICONS.thunderstorm,  "Thunderstorm"),
    96: WeatherCondition(96, ICONS.hail,          "Thunderstorm with hail"),
    99: WeatherCondition(99, ICONS.hail,          "Thunderstorm with heavy hail"),
}

WIND_DIRECTIONS: Final[list[str]] = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"
]

# Nerd Font v3 Material Design arrows (nf-md-arrow_*)
WIND_ARROWS: Final[dict[str, str]] = {
    "N": "󰁝", "NNE": "󰁜", "NE": "󰁜", "ENE": "󰁜",
    "E": "󰁔", "ESE": "󰁃", "SE": "󰁃", "SSE": "󰁃",
    "S": "󰁅", "SSW": "󰁂", "SW": "󰁂", "WSW": "󰁂",
    "W": "󰁍", "WNW": "󰁛", "NW": "󰁛", "NNW": "󰁛"
}

# Nerd Font v3 clock faces (nf-md-clock_time_twelve .. eleven)
CLOCK_ICONS: Final[list[str]] = [
    "󱑊", "󱐿", "󱑀", "󱑁", "󱑂", "󱑃",
    "󱑄", "󱑅", "󱑆", "󱑇", "󱑈", "󱑉"
]

UV_THRESHOLDS: Final[list[tuple[float, str, SeverityLevel]]] = [
    (3, "Low", SeverityLevel.LOW),
    (6, "Moderate", SeverityLevel.MODERATE),
    (8, "High", SeverityLevel.HIGH),
    (11, "Very High", SeverityLevel.VERY_HIGH),
]

HUMIDITY_LEVELS: Final[list[tuple[int, str, SeverityLevel]]] = [
    (20, f"{ICONS.hum_extreme_dry} Extreme Dry {ICONS.hum_extreme_dry}", SeverityLevel.EXTREME),
    (30, f"{ICONS.hum_very_dry} Very Dry {ICONS.hum_very_dry}", SeverityLevel.VERY_HIGH),
    (40, f"{ICONS.hum_pleasant} Pleasant {ICONS.hum_pleasant}", SeverityLevel.HIGH),
    (50, f"{ICONS.hum_perfect} Perfect {ICONS.hum_perfect}", SeverityLevel.LOW),
    (60, f"{ICONS.hum_bit_humid} Little Bit Humid {ICONS.hum_bit_humid}", SeverityLevel.MODERATE),
    (70, f"{ICONS.hum_sticky} Getting Sticky {ICONS.hum_sticky}", SeverityLevel.MODERATE),
    (80, f"{ICONS.hum_humid} Properly Humid Now {ICONS.hum_humid}", SeverityLevel.MODERATE),
    (90, f"{ICONS.hum_sauna} Tropical Sauna Mode {ICONS.hum_sauna}", SeverityLevel.HIGH),
]


# ============================================================================
# THEME & COLOR MANAGEMENT (Matugen CSS)
# ============================================================================

@dataclass(frozen=True)
class ColorTheme:
    """Immutable color theme container mapped from matugen colors.css."""
    white: str = "#e2e2e9"
    red: str = "#ffb4ab"
    yellow: str = "#adc6ff"
    green: str = "#bfc6dc"
    blue: str = "#8fb4ff"
    cyan: str = "#a6c8ff"
    purple: str = "#dfb8e7"
    bright_black: str = "#44474f"
    orange: str = "#e6b99a"
    primary: str = "#adc6ff"
    on_primary: str = "#002e69"

    def get(self, key: str) -> str:
        """Safe color retrieval with fallback to white."""
        return getattr(self, key, self.white)

    @staticmethod
    def _parse_css_colors(css_text: str) -> dict[str, str]:
        cleaned = re.sub(r"/\*.*?\*/", "", css_text, flags=re.DOTALL)
        parsed: dict[str, str] = {}

        for match in re.finditer(r"@define-color\s+([\w-]+)\s+(#[0-9a-fA-F]{6,8})\s*;", cleaned):
            key = match.group(1).strip().lower().replace("-", "_")
            parsed[key] = match.group(2)

        for match in re.finditer(r"--([\w-]+)\s*:\s*(#[0-9a-fA-F]{6,8})\s*;", cleaned):
            key = match.group(1).strip().lower().replace("-", "_")
            parsed.setdefault(key, match.group(2))

        return parsed

    @classmethod
    def from_matugen_css(cls, css_path: Path) -> ColorTheme:
        """Load theme colors from ~/.config/niri/waybar/colors.css."""
        defaults = cls()

        if not css_path.exists():
            return defaults

        try:
            content = css_path.read_text(encoding="utf-8")
            tokens = cls._parse_css_colors(content)

            def pick(*keys: str, fallback: str) -> str:
                for k in keys:
                    norm = k.replace("-", "_")
                    if norm in tokens:
                        return tokens[norm]
                return fallback

            primary = pick("primary", fallback=defaults.primary)
            on_primary = pick("on_primary", fallback=defaults.on_primary)
            secondary = pick("secondary", fallback=defaults.green)
            tertiary = pick("tertiary", fallback=defaults.purple)
            error = pick("error", fallback=defaults.red)

            return cls(
                white=pick("on_surface", "on_background", fallback=defaults.white),
                red=error,
                yellow=pick("tertiary_fixed", "tertiary", fallback=defaults.yellow),
                green=pick("secondary_fixed", "secondary", fallback=secondary),
                blue=pick("primary_fixed_dim", "primary", fallback=primary),
                cyan=pick("primary_fixed", "secondary", fallback=defaults.cyan),
                purple=tertiary,
                bright_black=pick("outline_variant", "surface_variant", "outline", fallback=defaults.bright_black),
                orange=pick("tertiary_container", "error_container", fallback=defaults.orange),
                primary=primary,
                on_primary=on_primary,
            )
        except (OSError, UnicodeDecodeError) as e:
            print(f"Matugen CSS load warning: {e}", file=sys.stderr)
            return defaults


THEME: Final = ColorTheme.from_matugen_css(CONFIG.matugen_css_file)


# ============================================================================
# TEMPERATURE COLOR MAPPING
# ============================================================================

@dataclass(frozen=True)
class TempColorMap:
    """Temperature-to-color mapping with threshold lookup."""
    thresholds: list[tuple[float, str]]

    def get_color(self, temp: float) -> str:
        """Get color for temperature using nearest threshold."""
        for max_temp, color in self.thresholds:
            if temp <= max_temp:
                return color
        return self.thresholds[-1][1] if self.thresholds else THEME.red


TEMP_COLORS: Final = TempColorMap([
    (15, THEME.blue),
    (18, THEME.blue),
    (21, THEME.cyan),
    (24, THEME.cyan),
    (27, THEME.green),
    (30, THEME.yellow),
    (32, THEME.yellow),
    (33, THEME.red),
    (100, THEME.red),
])


# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def get_uv_info(uv_index: float) -> tuple[str, SeverityLevel]:
    """Get UV description and severity level."""
    for threshold, desc, level in UV_THRESHOLDS:
        if uv_index < threshold:
            return (desc, level)
    return ("Extreme", SeverityLevel.EXTREME)


def get_humidity_info(humidity: int) -> tuple[str, SeverityLevel]:
    """Get humidity description and severity level."""
    for threshold, desc, level in HUMIDITY_LEVELS:
        if humidity < threshold:
            return (desc, level)
    return (f"{ICONS.hum_underwater} Basically Underwater {ICONS.hum_underwater}", SeverityLevel.EXTREME)


def format_temp(temp: float) -> str:
    """Format temperature with appropriate color."""
    color = TEMP_COLORS.get_color(temp)
    return f"<span foreground='{color}'>{temp:.1f}°C</span>"


def format_severity(value: Any, level: SeverityLevel, suffix: str = "") -> str:
    """Format a value with its severity color."""
    color = THEME.get(level.color_key)
    return f"<span foreground='{color}'>{value}{suffix}</span>"


# ============================================================================
# API & CACHING
# ============================================================================

class WeatherAPIError(Exception):
    """Custom exception for weather API failures."""
    pass


class CacheManager:
    """JSON-based cache manager with atomic writes and corruption recovery."""

    def __init__(self, cache_path: Path, timeout: int):
        self.path = cache_path
        self.timeout = timeout
        self.meta_path = cache_path.with_suffix(".meta")

    def _is_valid(self) -> bool:
        """Check if cache exists and is not expired."""
        if not self.path.exists():
            return False

        try:
            mtime = self.path.stat().st_mtime
            return (time.time() - mtime) < self.timeout
        except OSError:
            return False

    def load(self) -> Optional[dict]:
        """Load cached data with corruption handling."""
        if not self._is_valid():
            return None

        try:
            with open(self.path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, UnicodeDecodeError, OSError) as e:
            print(f"Cache corrupted, refreshing: {e}", file=sys.stderr)
            self.clear()
            return None

    def save(self, data: dict) -> None:
        """Atomic cache write to prevent corruption during write."""
        tmp_path = self.path.with_suffix(".tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            tmp_path.replace(self.path)
        except OSError as e:
            print(f"Cache write failed: {e}", file=sys.stderr)
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def clear(self) -> None:
        """Clear cache files."""
        for p in [self.path, self.meta_path]:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


def build_api_url(lat: float, lon: float) -> str:
    """Construct Open-Meteo API URL with required parameters."""
    base = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": ",".join([
            "temperature_2m", "relative_humidity_2m", "apparent_temperature",
            "precipitation", "rain", "weather_code", "wind_speed_10m",
            "wind_direction_10m", "uv_index"
        ]),
        "hourly": ",".join([
            "temperature_2m", "weather_code", "precipitation_probability",
            "precipitation", "is_day"
        ]),
        "daily": ",".join([
            "weather_code", "temperature_2m_max", "temperature_2m_min",
            "precipitation_probability_max", "sunrise", "sunset"
        ]),
        "timezone": "auto",
    }
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return f"{base}?{query}"


def fetch_weather_data(url: str, timeout: int) -> dict:
    """
    Fetch weather data with retry logic and proper error handling.
    Uses standard library only for reduced dependency footprint.
    """
    headers = {
        "User-Agent": "WaybarWeatherModule/2.0",
        "Accept": "application/json",
    }

    last_error: Optional[Exception] = None

    for attempt in range(2):
        try:
            req = Request(url, headers=headers, method="GET")
            with urlopen(req, timeout=timeout) as response:
                if response.status != 200:
                    raise WeatherAPIError(f"HTTP {response.status}")
                data = json.loads(response.read().decode("utf-8"))
                return data
        except (HTTPError, URLError, TimeoutError) as e:
            last_error = e
            if attempt == 0:
                time.sleep(0.5)
            continue
        except json.JSONDecodeError as e:
            raise WeatherAPIError(f"Invalid JSON response: {e}")

    raise WeatherAPIError(f"Failed after retries: {last_error}")


def get_weather_data() -> Optional[dict]:
    """Get weather data with caching and fallback."""
    cache = CacheManager(CONFIG.cache_file, CONFIG.cache_timeout)

    cached = cache.load()
    if cached is not None:
        return cached

    url = build_api_url(CONFIG.lat, CONFIG.lon)
    try:
        data = fetch_weather_data(url, CONFIG.api_timeout)
        cache.save(data)
        return data
    except WeatherAPIError as e:
        print(f"Weather API error: {e}", file=sys.stderr)
        return None


# ============================================================================
# DATA PARSING
# ============================================================================

def parse_current_weather(data: dict) -> CurrentWeather:
    """Parse current weather from API response with validation."""
    try:
        curr = data["current"]

        temp = float(curr["temperature_2m"])
        feels_like = float(curr["apparent_temperature"])
        humidity = int(curr["relative_humidity_2m"])
        wind_speed = float(curr["wind_speed_10m"])
        wind_dir = float(curr["wind_direction_10m"])
        uv = float(curr.get("uv_index", 0))
        code = int(curr["weather_code"])

        return CurrentWeather(
            temp=temp,
            feels_like=feels_like,
            humidity=humidity,
            wind=WindInfo(wind_speed, wind_dir),
            uv_index=uv,
            condition=WeatherCondition.from_code(code),
            precipitation=float(curr.get("precipitation", 0)),
        )
    except (KeyError, TypeError, ValueError) as e:
        raise WeatherAPIError(f"Invalid current weather data: {e}")


def parse_hourly_data(data: dict, current_time: datetime) -> list[dict]:
    """
    Parse hourly forecast starting from current hour.
    Returns structured data for next 24 hours.
    """
    try:
        hourly = data["hourly"]
        times = hourly["time"]
        temps = hourly["temperature_2m"]
        codes = hourly["weather_code"]
        probs = hourly["precipitation_probability"]

        current_iso = current_time.strftime("%Y-%m-%dT%H")
        start_idx = None

        for i, t in enumerate(times):
            if t.startswith(current_iso):
                start_idx = i
                break

        if start_idx is None:
            now_ts = current_time.timestamp()
            for i, t in enumerate(times):
                dt = datetime.fromisoformat(t)
                if dt.timestamp() >= now_ts:
                    start_idx = i
                    break
            if start_idx is None:
                start_idx = 0

        result = []
        for i in range(start_idx, min(start_idx + 24, len(times))):
            result.append({
                "time": datetime.fromisoformat(times[i]),
                "temp": float(temps[i]),
                "code": int(codes[i]),
                "precip_prob": int(probs[i]),
            })

        return result
    except (KeyError, IndexError, ValueError) as e:
        raise WeatherAPIError(f"Invalid hourly data: {e}")


def parse_daily_data(data: dict) -> list[dict]:
    """Parse daily forecast for next 7 days."""
    try:
        daily = data["daily"]
        times = daily["time"]
        codes = daily["weather_code"]
        max_temps = daily["temperature_2m_max"]
        min_temps = daily["temperature_2m_min"]
        rain_probs = daily.get("precipitation_probability_max", [0] * len(times))

        result = []
        for i in range(1, min(7, len(times))):
            result.append({
                "date": datetime.fromisoformat(times[i]),
                "code": int(codes[i]),
                "temp_max": float(max_temps[i]),
                "temp_min": float(min_temps[i]),
                "rain_prob": int(rain_probs[i]) if i < len(rain_probs) else 0,
            })

        return result
    except (KeyError, IndexError, ValueError) as e:
        raise WeatherAPIError(f"Invalid daily data: {e}")


# ============================================================================
# OUTPUT FORMATTING
# ============================================================================

SEPARATOR_WIDTH: Final = 50


class TooltipBuilder:
    """Builder pattern for constructing Pango-formatted tooltips."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def add_header(self, text: str, color: str = THEME.yellow) -> None:
        """Add a large, colored header."""
        self.lines.append(f"<span size='large' foreground='{color}'><b>{html.escape(text)}</b></span>")

    def add_line(self, text: str) -> None:
        """Add a regular line with HTML escaping."""
        self.lines.append(html.escape(text))

    def add_raw(self, text: str) -> None:
        """Add raw HTML (use with caution)."""
        self.lines.append(text)

    def add_separator(self) -> None:
        """Add visual spacing."""
        self.lines.append("")

    def add_divider(self) -> None:
        """Add a horizontal rule separator line."""
        self.lines.append(f"<span foreground='{THEME.bright_black}'>{'─' * SEPARATOR_WIDTH}</span>")

    def build(self) -> str:
        """Finalize tooltip content."""
        return "\n".join(self.lines)


def format_hourly_line(hour_data: dict, is_tomorrow: bool = False) -> str:
    """Format a single hour entry with monospace alignment."""
    dt = hour_data["time"]
    temp = hour_data["temp"]
    code = hour_data["code"]
    prob = hour_data["precip_prob"]

    condition = WeatherCondition.from_code(code)
    clock_idx = dt.hour % 12
    clock_icon = CLOCK_ICONS[clock_idx]

    time_str = dt.strftime(f"{clock_icon} %H:%M")

    rain_color = THEME.blue if prob > 0 else THEME.bright_black
    rain_str = f"<span foreground='{rain_color}'>{ICONS.precip} {prob:>2}%</span>"

    temp_color = TEMP_COLORS.get_color(temp)
    temp_str = f"<span foreground='{temp_color}'>{temp:>5.1f}°C</span>"

    desc = condition.description
    if len(desc) > 16:
        desc = desc[:14] + ".."

    return (
        f"<span font_family='JetBrainsMono Nerd Font'>"
        f"{time_str:<14}   {rain_str}   {temp_str}   {condition.icon}  {html.escape(desc)}"
        f"</span>"
    )


def format_daily_line(day_data: dict) -> str:
    """Format a single day entry for extended forecast."""
    dt = day_data["date"]
    code = day_data["code"]
    t_min = day_data["temp_min"]
    t_max = day_data["temp_max"]
    prob = day_data["rain_prob"]

    condition = WeatherCondition.from_code(code)

    day_num = dt.strftime("%d")
    day_name = calendar.day_name[dt.weekday()]

    day_badge = f"<span background='{THEME.primary}' foreground='{THEME.on_primary}'> {day_num} </span>"

    rain_color = THEME.blue if prob > 0 else THEME.bright_black
    rain_str = f"<span foreground='{rain_color}'>{ICONS.precip} {prob:>2}%</span>"

    min_color = TEMP_COLORS.get_color(t_min)
    max_color = TEMP_COLORS.get_color(t_max)
    temp_str = (
        f"{ICONS.temp_min} <span foreground='{min_color}'>{t_min:>2.0f}</span> "
        f"{ICONS.temp_max} <span foreground='{max_color}'>{t_max:>2.0f}</span>"
    )

    desc = condition.description
    if len(desc) > 14:
        desc = desc[:12] + ".."

    return (
        f"<span font_family='JetBrainsMono Nerd Font'>"
        f"{day_badge}  {day_name:<10}   {rain_str}   {temp_str}   {condition.icon}  {html.escape(desc)}"
        f"</span>"
    )


def build_tooltip(
    current: CurrentWeather,
    hourly: list[dict],
    daily: list[dict],
    sunrise: str,
    sunset: str
) -> str:
    """Construct full tooltip content."""
    builder = TooltipBuilder()

    location_header = f"{ICONS.location} {CONFIG.display_name} - {current.condition.icon} {current.condition.description}"
    builder.add_header(location_header)
    builder.add_divider()

    temp_line = f"{ICONS.thermometer} {format_temp(current.temp)} (Feels {format_temp(current.feels_like)})"
    builder.add_raw(temp_line)
    builder.add_line(f"{ICONS.sunrise}  {sunrise}  {ICONS.sunset}  {sunset}")
    builder.add_separator()

    uv_desc, uv_level = get_uv_info(current.uv_index)
    hum_desc, hum_level = get_humidity_info(current.humidity)
    fire_desc, fire_level = current.fire_danger

    builder.add_raw(
        f"{ICONS.humidity} {format_severity(current.humidity, hum_level, '%')} {html.escape(hum_desc)}"
    )
    builder.add_raw(
        f"{ICONS.wind} {format_severity(f'{current.wind.arrow} {current.wind.direction} {current.wind.speed_kph:.0f}km/h', current.wind.severity)} "
        f"({current.wind.severity.name.replace('_', ' ').title()})"
    )
    builder.add_raw(
        f"{ICONS.uv} {format_severity(f'UV: {current.uv_index:.1f}', uv_level)} ({uv_desc})"
    )
    builder.add_raw(
        f"{ICONS.fire} {format_severity(f'Fire: {fire_desc}', fire_level)}"
    )
    builder.add_divider()

    builder.add_header(f"{ICONS.today} Today", THEME.yellow)
    builder.add_divider()
    for hour in hourly[:12]:
        builder.add_raw(format_hourly_line(hour))

    builder.add_divider()
    builder.add_header(f"{ICONS.forecast} Extended Forecast", THEME.blue)
    builder.add_divider()
    for i, day in enumerate(daily):
        builder.add_raw(format_daily_line(day))
        if i < len(daily) - 1:
            builder.add_separator()

    return builder.build()


# ============================================================================
# MAIN ENTRY POINT
# ============================================================================

def create_error_output(message: str, tooltip: Optional[str] = None) -> None:
    """Output standardized error JSON for Waybar."""
    output = {
        "text": html.escape(message),
        "tooltip": html.escape(tooltip or message),
        "class": "weather-error",
        "markup": "pango",
    }
    print(json.dumps(output, ensure_ascii=False))
    sys.exit(0)

def create_weather_output(current: CurrentWeather, tooltip: str) -> None:
    """Output standardized weather JSON for Waybar."""
    text = f"<span font_family='JetBrainsMono Nerd Font' font_weight='normal'>{current.condition.icon}  <span foreground='{THEME.white}'>{current.temp:.0f}°C</span>  </span>"

    output = {
        "text": text,
        "tooltip": f"<span font_family='JetBrainsMono Nerd Font' font_weight='normal' size='10240'>{tooltip}</span>",
        "class": "weather",
        "markup": "pango",
    }
    print(json.dumps(output, ensure_ascii=False))

def main() -> None:
    """Main entry point with comprehensive error handling."""
    try:
        data = get_weather_data()
        if data is None:
            create_error_output("N/A", "Weather data unavailable\nCheck connection or cache")
            return

        current = parse_current_weather(data)

        now = datetime.now(timezone.utc).astimezone()
        hourly = parse_hourly_data(data, now)
        daily = parse_daily_data(data)

        try:
            today_data = data["daily"]
            sunrise = today_data["sunrise"][0].split("T")[1][:5]
            sunset = today_data["sunset"][0].split("T")[1][:5]
        except (KeyError, IndexError):
            sunrise, sunset = "N/A", "N/A"

        tooltip = build_tooltip(current, hourly, daily, sunrise, sunset)
        create_weather_output(current, tooltip)

    except WeatherAPIError as e:
        create_error_output("API Error", str(e))
    except json.JSONDecodeError as e:
        create_error_output("Data Error", f"Failed to parse weather data: {e}")
    except OSError as e:
        create_error_output("System Error", f"File/IO error: {e}")
    except Exception as e:
        create_error_output("Error", f"Unexpected error: {type(e).__name__}: {e}")
        raise


if __name__ == "__main__":
    main()
