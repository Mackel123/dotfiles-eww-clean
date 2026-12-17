#!/usr/bin/env python3
"""
WAYBAR GPU MODULE - AMD Edition (Matugen CSS Theme Version)
High-performance system monitoring with caching, proper error handling, and modularity.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Optional, Union


# ============================================================================
# CONFIGURATION & CONSTANTS
# ============================================================================

class Config:
    """Centralized configuration with type safety."""
    GPU_ICON: str = " 󰾲 "
    TOOLTIP_WIDTH: int = 35
    UPDATE_INTERVAL: float = 1.0  # seconds
    MATUGEN_CSS_PATH: Path = Path.home() / ".config/niri/waybar/colors.css"

    # GPU identification
    GPU_PCI_IDS: ClassVar[dict[str, str]] = {
        "0x73bf": "AMD Radeon RX 6800",
        "0x73df": "AMD Radeon RX 6800 XT",
        "0x73af": "AMD Radeon RX 6900 XT",
        "0x744c": "AMD Radeon RX 7900 XTX",
        "0x7480": "AMD Radeon RX 7600",
    }

    # Sysfs paths
    DRM_BASE: Path = Path("/sys/class/drm")
    DEFAULT_FAN_MAX: int = 3300
    DEFAULT_TDP: float = 250.0

    # Process detection
    GPU_PROCESS_NAMES: frozenset[str] = frozenset({
        'chrome', 'chromium', 'firefox', 'zen', 'steam', 'proton',
        'wine', 'vkcube', 'glxgears', 'obs', 'kdenlive', 'blender',
        'gamescope', 'mangohud'
    })


# ============================================================================
# DATA STRUCTURES
# ============================================================================

@dataclass(slots=True)
class GPUStats:
    """Container for GPU metrics with validation."""
    name: str = "AMD GPU"
    temperature: int = 0
    utilization: int = 0
    power_draw: float = 0.0
    power_limit: float = Config.DEFAULT_TDP
    vram_used: int = 0
    vram_total: int = 0
    fan_rpm: int = 0
    fan_percent: float = 0.0
    device_path: Optional[Path] = None

    @property
    def vram_percent(self) -> float:
        return (self.vram_used / self.vram_total * 100) if self.vram_total > 0 else 0.0

    @property
    def power_percent(self) -> float:
        return (self.power_draw / self.power_limit * 100) if self.power_limit > 0 else 0.0

    def is_valid(self) -> bool:
        """Check if stats represent a valid GPU reading."""
        return self.device_path is not None and self.vram_total > 0


@dataclass(slots=True)
class ProcessInfo:
    """Lightweight process information."""
    pid: int
    name: str
    memory_mb: int


# ============================================================================
# THEME MANAGEMENT (Matugen CSS)
# ============================================================================

class ThemeManager:
    """Load theme colors from matugen generated colors.css with caching."""

    _cache: ClassVar[Optional[dict[str, str]]] = None

    # Default Material / Matugen palette fallback
    _DEFAULT_COLORS: ClassVar[dict[str, str]] = {
        "primary": "#adc6ff",
        "on_primary": "#002e69",
        "primary_container": "#1b4488",
        "on_primary_container": "#d8e2ff",
        "secondary": "#bfc6dc",
        "on_secondary": "#293041",
        "secondary_container": "#3f4759",
        "on_secondary_container": "#dbe2f9",
        "tertiary": "#dfb8e7",
        "on_tertiary": "#412449",
        "tertiary_container": "#593b61",
        "on_tertiary_container": "#fcd7ff",
        "error": "#ffb4ab",
        "on_error": "#690005",
        "error_container": "#93000a",
        "on_error_container": "#ffdad6",
        "background": "#111318",
        "on_background": "#e2e2e9",
        "surface": "#111318",
        "on_surface": "#e2e2e9",
        "surface_variant": "#44474f",
        "on_surface_variant": "#c4c6d0",
        "outline": "#8e9099",
        "outline_variant": "#44474f",
    }

    _DEFINE_COLOR_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"@define-color\s+([\w-]+)\s+(#[0-9a-fA-F]{6,8})\s*;"
    )
    _CSS_VAR_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"--([\w-]+)\s*:\s*(#[0-9a-fA-F]{6,8})\s*;"
    )

    @classmethod
    def _normalize_key(cls, raw_name: str) -> str:
        return raw_name.strip().lower().replace("-", "_")

    @classmethod
    def _parse_css_colors(cls, css_text: str) -> dict[str, str]:
        # Strip CSS block comments before parsing
        cleaned = re.sub(r"/\*.*?\*/", "", css_text, flags=re.DOTALL)
        parsed: dict[str, str] = {}

        for match in cls._DEFINE_COLOR_RE.finditer(cleaned):
            key = cls._normalize_key(match.group(1))
            parsed[key] = match.group(2)

        for match in cls._CSS_VAR_RE.finditer(cleaned):
            key = cls._normalize_key(match.group(1))
            parsed.setdefault(key, match.group(2))

        return parsed

    @classmethod
    def load(cls, force_reload: bool = False) -> dict[str, str]:
        """Load matugen colors from ~/.config/niri/waybar/colors.css with caching."""
        if cls._cache is not None and not force_reload:
            return cls._cache

        css_path = Config.MATUGEN_CSS_PATH
        if not css_path.exists():
            cls._cache = cls._DEFAULT_COLORS.copy()
            return cls._cache

        try:
            parsed = cls._parse_css_colors(css_path.read_text(encoding="utf-8"))
            cls._cache = {**cls._DEFAULT_COLORS, **parsed}
        except (OSError, UnicodeError):
            cls._cache = cls._DEFAULT_COLORS.copy()

        return cls._cache


# ============================================================================
# COLOR MANAGEMENT (Optimized with bisect + Matugen tokens)
# ============================================================================

class ColorManager:
    """High-performance color lookup using binary search and matugen tokens."""

    _TEMP_THRESHOLDS: ClassVar[list[int]] = [0, 36, 46, 55, 66, 76, 86, 999]
    _POWER_THRESHOLDS: ClassVar[list[float]] = [0.0, 21.0, 41.0, 61.0, 76.0, 86.0, 96.0, 999.0]

    def __init__(self, colors: dict[str, str]):
        self._colors = colors

        def pick(*keys: str, fallback_key: str = "primary") -> str:
            for k in keys:
                norm = k.replace("-", "_")
                if norm in colors:
                    return colors[norm]
            return colors.get(fallback_key, "#adc6ff")

        # Low -> Moderate -> High -> Critical gradient using matugen roles
        low_cool = pick("tertiary_fixed_dim", "tertiary", "secondary", fallback_key="secondary")
        cool_mid = pick("primary_fixed", "primary", fallback_key="primary")
        normal_good = pick("primary", "secondary", fallback_key="primary")
        warm_warn = pick("tertiary", "secondary_container", fallback_key="tertiary")
        high_warn = pick("tertiary_container", "error_container", fallback_key="tertiary")
        hot_danger = pick("error", fallback_key="error")
        peak_danger = pick("on_error_container", "error", fallback_key="error")

        self._gradient: list[str] = [
            low_cool,
            cool_mid,
            normal_good,
            warm_warn,
            high_warn,
            hot_danger,
            peak_danger,
        ]

    def get_temp_color(self, temp: Union[int, float]) -> str:
        """O(log n) color lookup for temperature."""
        try:
            temp_val = int(temp)
            idx = bisect_right(self._TEMP_THRESHOLDS, temp_val) - 1
            return self._gradient[max(0, min(idx, len(self._gradient) - 1))]
        except (TypeError, ValueError):
            return self._colors["on_surface"]

    def get_power_color(self, power: Union[int, float]) -> str:
        """O(log n) color lookup for power / load / vram / fan."""
        try:
            power_val = float(power)
            idx = bisect_right(self._POWER_THRESHOLDS, power_val) - 1
            return self._gradient[max(0, min(idx, len(self._gradient) - 1))]
        except (TypeError, ValueError):
            return self._colors["on_surface"]


# ============================================================================
# GPU DATA COLLECTOR (With Caching)
# ============================================================================

class GPUCollector:
    """Efficient GPU data collection with path caching."""

    def __init__(self):
        self._drm_path: Optional[Path] = None
        self._hwmon_path: Optional[Path] = None
        self._gpu_name: Optional[str] = None
        self._initialized: bool = False

    def _find_drm_device(self) -> Optional[Path]:
        """Find AMD GPU device path with caching."""
        if self._drm_path:
            return self._drm_path

        for card_num in range(4):
            card_path = Config.DRM_BASE / f"card{card_num}/device"
            if not card_path.exists():
                continue

            vendor_path = card_path / "vendor"
            if vendor_path.exists():
                try:
                    vendor = vendor_path.read_text().strip()
                    if vendor in ["0x1002", "0x1022"]:
                        self._drm_path = card_path
                        return card_path
                except (IOError, OSError):
                    continue

            if (card_path / "mem_info_vram_total").exists():
                self._drm_path = card_path
                return card_path

        return None

    def _get_hwmon_path(self) -> Optional[Path]:
        """Cache hwmon path to avoid repeated directory listings."""
        if self._hwmon_path:
            return self._hwmon_path

        drm_path = self._find_drm_device()
        if not drm_path:
            return None

        hwmon_base = drm_path / "hwmon"
        if not hwmon_base.exists():
            return None

        try:
            hwmon_dirs = [d for d in hwmon_base.iterdir() if d.name.startswith("hwmon")]
            if hwmon_dirs:
                self._hwmon_path = hwmon_dirs[0]
                return self._hwmon_path
        except (IOError, OSError):
            pass

        return None

    def _read_int(self, path: Path, divisor: int = 1, default: int = 0) -> int:
        """Safe integer reading from sysfs."""
        try:
            return int(path.read_text().strip()) // divisor
        except (IOError, OSError, ValueError):
            return default

    def _read_float(self, path: Path, divisor: float = 1.0, default: float = 0.0) -> float:
        """Safe float reading from sysfs."""
        try:
            return float(path.read_text().strip()) / divisor
        except (IOError, OSError, ValueError):
            return default

    def _identify_gpu(self, device_path: Path) -> str:
        """Identify GPU model with caching."""
        if self._gpu_name:
            return self._gpu_name

        device_file = device_path / "device"
        if device_file.exists():
            try:
                device_id = device_file.read_text().strip()
                for pci_id, name in Config.GPU_PCI_IDS.items():
                    if pci_id in device_id:
                        self._gpu_name = name
                        return name
            except (IOError, OSError):
                pass

        subsystem_file = device_path / "subsystem_device"
        if subsystem_file.exists():
            try:
                sub_id = subsystem_file.read_text().strip()
                if sub_id in Config.GPU_PCI_IDS:
                    self._gpu_name = Config.GPU_PCI_IDS[sub_id]
                    return self._gpu_name
            except (IOError, OSError):
                pass

        self._gpu_name = "AMD Radeon GPU"
        return self._gpu_name

    def _read_temperature(self, hwmon: Path, drm: Path) -> int:
        """Read temperature with multiple fallback strategies."""
        temp_path = hwmon / "temp1_input"
        if temp_path.exists():
            val = self._read_int(temp_path, divisor=1000)
            if val > 0:
                return val

        for temp_file in ["temp2_input", "temp3_input"]:
            temp_path = hwmon / temp_file
            if temp_path.exists():
                val = self._read_int(temp_path, divisor=1000)
                if val > 0:
                    return val

        try:
            result = subprocess.run(
                ["sensors"], capture_output=True, text=True, timeout=2
            )
            for line in result.stdout.splitlines():
                if "edge" in line.lower() or "junction" in line.lower():
                    match = re.search(r'\+?([\d.]+)', line)
                    if match:
                        return int(float(match.group(1)))
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass

        return 0

    def _read_power(self, hwmon: Path) -> float:
        """Read power consumption with fallback strategies."""
        power_path = hwmon / "power1_average"
        if power_path.exists():
            return self._read_float(power_path, divisor=1000000.0)

        power_path = hwmon / "power1_input"
        if power_path.exists():
            return self._read_float(power_path, divisor=1000000.0)

        power_path = hwmon / "power1_cap"
        if power_path.exists():
            return 0.0

        return 0.0

    def _read_fan(self, hwmon: Path) -> tuple[int, float]:
        """Read fan RPM and calculate percentage."""
        fan_input = hwmon / "fan1_input"
        fan_max = hwmon / "fan1_max"
        pwm = hwmon / "pwm1"
        pwm_max = hwmon / "pwm1_max"

        rpm = self._read_int(fan_input) if fan_input.exists() else 0

        if pwm.exists():
            pwm_val = self._read_int(pwm)
            pwm_max_val = self._read_int(pwm_max, default=255) if pwm_max.exists() else 255
            if pwm_max_val > 0:
                return rpm, (pwm_val / pwm_max_val * 100)

        if fan_max.exists():
            max_rpm = self._read_int(fan_max)
            if max_rpm > 0 and rpm > 0:
                return rpm, (rpm / max_rpm * 100)

        return rpm, 0.0

    def collect(self) -> GPUStats:
        """Collect all GPU metrics efficiently."""
        stats = GPUStats()

        drm_path = self._find_drm_device()
        if not drm_path:
            return stats

        stats.device_path = drm_path
        stats.name = self._identify_gpu(drm_path)
        hwmon = self._get_hwmon_path()

        busy_path = drm_path / "gpu_busy_percent"
        stats.utilization = self._read_int(busy_path)

        vram_used_path = drm_path / "mem_info_vram_used"
        vram_total_path = drm_path / "mem_info_vram_total"

        if vram_total_path.exists():
            stats.vram_total = self._read_int(vram_total_path, divisor=1024 * 1024)
            stats.vram_used = self._read_int(vram_used_path, divisor=1024 * 1024)
        else:
            stats.vram_total = 16384

        if hwmon:
            stats.temperature = self._read_temperature(hwmon, drm_path)
            stats.power_draw = self._read_power(hwmon)
            stats.fan_rpm, stats.fan_percent = self._read_fan(hwmon)

            cap_path = hwmon / "power1_cap"
            if cap_path.exists():
                stats.power_limit = self._read_float(
                    cap_path, divisor=1000000.0, default=Config.DEFAULT_TDP
                )

        return stats


# ============================================================================
# PROCESS DETECTION (Optimized Alternative to psutil)
# ============================================================================

class ProcessDetector:
    """Lightweight process detection without full psutil scan."""

    @staticmethod
    def find_gpu_processes(max_results: int = 3) -> list[ProcessInfo]:
        """Find likely GPU processes by examining /proc directly."""
        processes: list[ProcessInfo] = []

        try:
            for pid_str in os.listdir("/proc"):
                if not pid_str.isdigit():
                    continue

                pid = int(pid_str)
                proc_dir = Path(f"/proc/{pid}")

                try:
                    cmdline = (proc_dir / "cmdline").read_text().split('\0')
                    if not cmdline or not cmdline[0]:
                        continue

                    exe_name = os.path.basename(cmdline[0]).lower()

                    if not any(gpu_proc in exe_name for gpu_proc in Config.GPU_PROCESS_NAMES):
                        continue

                    status_file = proc_dir / "status"
                    mem_mb = 0
                    if status_file.exists():
                        for line in status_file.read_text().splitlines():
                            if line.startswith("VmRSS:"):
                                parts = line.split()
                                if len(parts) >= 2:
                                    mem_mb = int(parts[1]) // 1024
                                break

                    processes.append(ProcessInfo(pid, exe_name, mem_mb))

                except (IOError, OSError, PermissionError):
                    continue

                if len(processes) >= max_results * 2:
                    break

        except (IOError, OSError):
            pass

        processes.sort(key=lambda p: p.memory_mb, reverse=True)
        return processes[:max_results]


# ============================================================================
# FORMATTING & OUTPUT
# ============================================================================

class TooltipFormatter:
    """Handles all tooltip formatting with Pango markup."""

    def __init__(self, colors: dict[str, str], color_mgr: ColorManager):
        self._colors = colors
        self._color_mgr = color_mgr
        self._width = Config.TOOLTIP_WIDTH - 2

    @staticmethod
    def strip_pango(text: str) -> str:
        """Remove Pango tags for width calculation."""
        text = re.sub(r'<span[^>]*>', '', text)
        text = re.sub(r'</span>', '', text)
        text = re.sub(r'<[^>]+>', '', text)
        return text

    def visible_len(self, text: str) -> int:
        return len(self.strip_pango(text))

    def center(self, text: str, pad_char: str = ' ') -> str:
        """Center text with Pango support."""
        vlen = self.visible_len(text)
        if vlen >= self._width:
            return text
        left = (self._width - vlen) // 2
        right = self._width - vlen - left
        return f"{pad_char * left}{text}{pad_char * right}"

    def left(self, text: str, pad_char: str = ' ') -> str:
        """Left-align text."""
        vlen = self.visible_len(text)
        if vlen >= self._width:
            return text
        return f"{text}{pad_char * (self._width - vlen)}"

    def _get_bar_segment(self, val: float, threshold: int) -> str:
        """Generate bar segment with color."""
        char_map = {80: "███", 60: "▅▅▅", 40: "▃▃▃", 20: "▂▂▂", 0: "───"}
        inactive_color = self._colors.get("surface_variant", self._colors["outline"])
        color = self._color_mgr.get_power_color(val) if val > threshold else inactive_color
        return f"<span foreground='{color}'>{char_map[threshold]}</span>"

    def generate_graphic(self, stats: GPUStats) -> list[str]:
        """Generate ASCII graphic representation."""
        temp_color = self._color_mgr.get_temp_color(stats.temperature)
        vram_pct = stats.vram_percent
        neutral_color = self._colors.get("on_surface_variant", self._colors["on_surface"])

        vram_colors = [
            self._color_mgr.get_power_color(vram_pct) if vram_pct > i * (100 / 6)
            else neutral_color
            for i in range(6)
        ]

        bars = []
        for thresh in [80, 60, 40, 20, 0]:
            bar_line = (
                f"{self._get_bar_segment(stats.utilization, thresh)} "
                f"{self._get_bar_segment(stats.power_percent, thresh)} "
                f"{self._get_bar_segment(stats.fan_percent, thresh)}"
            )
            bars.append(bar_line)

        bg = lambda t: f"<span foreground='{temp_color}'>{t}</span>"
        f_c = self._colors["on_surface"]

        return [
            f"<span foreground='{f_c}'>╭─────────────────╮</span>",
            f"<span foreground='{f_c}'> </span><span foreground='{vram_colors[5]}'>███</span><span foreground='{f_c}'> │</span>{bg('░░░░░░░░░░░░░░░░░')}<span foreground='{f_c}'>│ </span><span foreground='{vram_colors[5]}'>███</span><span foreground='{f_c}'> </span>",
            f"<span foreground='{f_c}'> </span><span foreground='{vram_colors[4]}'>███</span><span foreground='{f_c}'> │</span>{bg('░░')}  󰓅      󰈐  {bg('░░')}<span foreground='{f_c}'>│ </span><span foreground='{vram_colors[4]}'>███</span><span foreground='{f_c}'> </span>",
            f"<span foreground='{f_c}'>  │</span>{bg('░░')} {bars[0]} {bg('░░')}<span foreground='{f_c}'>│  </span>",
            f"<span foreground='{f_c}'> </span><span foreground='{vram_colors[3]}'>███</span><span foreground='{f_c}'> │</span>{bg('░░')} {bars[1]} {bg('░░')}<span foreground='{f_c}'>│ </span><span foreground='{vram_colors[3]}'>███</span><span foreground='{f_c}'> </span>",
            f"<span foreground='{f_c}'> </span><span foreground='{vram_colors[2]}'>███</span><span foreground='{f_c}'> │</span>{bg('░░')} {bars[2]} {bg('░░')}<span foreground='{f_c}'>│ </span><span foreground='{vram_colors[2]}'>███</span><span foreground='{f_c}'> </span>",
            f"<span foreground='{f_c}'>  │</span>{bg('░░')} {bars[3]} {bg('░░')}<span foreground='{f_c}'>│  </span>",
            f"<span foreground='{f_c}'> </span><span foreground='{vram_colors[1]}'>███</span><span foreground='{f_c}'> │</span>{bg('░░')} {bars[4]} {bg('░░')}<span foreground='{f_c}'>│ </span><span foreground='{vram_colors[1]}'>███</span><span foreground='{f_c}'> </span>",
            f"<span foreground='{f_c}'> </span><span foreground='{vram_colors[0]}'>███</span><span foreground='{f_c}'> │</span>{bg('░░░░░░░░░░░░░░░░░')}<span foreground='{f_c}'>│ </span><span foreground='{vram_colors[0]}'>███</span><span foreground='{f_c}'> </span>",
            f"<span foreground='{f_c}'>╰─────────────────╯</span>"
        ]

    def format_tooltip(self, stats: GPUStats, processes: list[ProcessInfo]) -> str:
        """Generate complete tooltip with all sections."""
        lines = []
        border_color = self._colors.get("outline_variant", self._colors["outline"])
        accent_color = self._colors["primary"]
        separator = "─" * self._width

        # Header
        header = self.left(
            f"<span foreground='{accent_color}'>{Config.GPU_ICON}</span> "
            f"<span foreground='{accent_color}'>GPU</span> - {stats.name}"
        )
        lines.append(self.center(header))
        lines.append(f"<span foreground='{border_color}'>{separator}</span>")

        # Stats section
        stats_lines = [
            f" │ Temperature: <span foreground='{self._color_mgr.get_temp_color(stats.temperature)}'>{stats.temperature}°C</span>",
            f"󰘚 │ V-RAM:       <span foreground='{self._color_mgr.get_power_color(stats.vram_percent)}'>{stats.vram_used} / {stats.vram_total} MB</span>",
            f" │ Power:       <span foreground='{self._color_mgr.get_power_color(stats.power_percent)}'>{stats.power_draw:.1f}W / {stats.power_limit:.0f}W</span>",
            f"󰓅 │ Utilization: <span foreground='{self._color_mgr.get_power_color(stats.utilization)}'>{stats.utilization}%</span>",
            f"󰈐 │ Fan Speed:   <span foreground='{self._color_mgr.get_power_color(stats.fan_percent)}'>{stats.fan_rpm} RPM ({stats.fan_percent:.0f}%)</span>"
        ]

        for line in stats_lines:
            lines.append(self.left(line))

        lines.append("")

        # Graphic section
        for line in self.generate_graphic(stats):
            lines.append(self.center(line))

        lines.append("")

        # Process section
        lines.append(self.left("Top GPU Processes:"))

        if processes:
            for proc in processes:
                name = proc.name[:14] + "…" if len(proc.name) > 15 else proc.name
                color = self._color_mgr.get_power_color(proc.memory_mb / 10)
                proc_line = f"• {name:<15} <span foreground='{color}'>󰘚 {proc.memory_mb}MB</span>"
                lines.append(self.left(proc_line))
        else:
            lines.append(self.left("<span size='small'>No active GPU processes detected</span>"))

        lines.append("")
        lines.append(f"<span foreground='{border_color}'>{separator}</span>")

        # Footer
        lines.append(self.center("󰍽 LMB: nvtop"))

        return f"<span font_family='JetBrainsMono Nerd Font' size='10240'>{'\n'.join(lines)}</span>"


# ============================================================================
# MAIN MODULE
# ============================================================================

class WaybarGPUModule:
    """Main Waybar GPU module orchestrator."""

    def __init__(self):
        self._collector = GPUCollector()
        self._detector = ProcessDetector()
        self._colors = ThemeManager.load()
        self._color_mgr = ColorManager(self._colors)
        self._formatter = TooltipFormatter(self._colors, self._color_mgr)

    def run(self) -> None:
        """Execute module and output JSON for Waybar."""
        try:
            stats = self._collector.collect()
            processes = self._detector.find_gpu_processes()
            temp_color = self._color_mgr.get_temp_color(stats.temperature)

            output = {
                "text": f"<span font_family='JetBrainsMono Nerd Font' font_weight='normal'>{Config.GPU_ICON} <span foreground='{temp_color}'>{stats.temperature}°C</span></span>",
                "tooltip": self._formatter.format_tooltip(stats, processes),
                "markup": "pango",
                "class": "gpu"
            }

            print(json.dumps(output))

        except Exception as e:
            error_color = self._colors["error"]
            error_output = {
                "text": f"{Config.GPU_ICON} <span foreground='{error_color}'>ERR</span>",
                "tooltip": f"<span foreground='{error_color}'>GPU module error: {str(e)}</span>",
                "markup": "pango",
                "class": "gpu error"
            }
            print(json.dumps(error_output))
            sys.exit(1)


# ============================================================================
# ENTRY POINT
# ============================================================================

if __name__ == "__main__":
    module = WaybarGPUModule()
    module.run()
