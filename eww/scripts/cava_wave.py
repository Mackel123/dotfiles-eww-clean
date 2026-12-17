#!/usr/bin/env python3
import os, sys, time, signal, colorsys, tempfile, subprocess

BARS = 180
WIDTH = 3490
HEIGHT = 140
MID_Y = HEIGHT / 2.0
NS = "http://www.w3.org/2000/svg"

def boost_vibrancy(hex_color, fallback):
    hex_color = hex_color.lstrip("#")
    if len(hex_color) != 6:
        return fallback
    r, g, b = tuple(int(hex_color[i:i+2], 16) / 255.0 for i in (0, 2, 4))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    s = max(s, 0.85)
    v = max(v, 0.95)
    nr, ng, nb = colorsys.hsv_to_rgb(h, s, v)
    return f"#{int(nr*255):02x}{int(ng*255):02x}{int(nb*255):02x}"

def load_matugen_vibrant():
    scss_path = os.path.expanduser("~/.config/eww/colors.scss")
    vars_map = {}
    if os.path.exists(scss_path):
        try:
            with open(scss_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("$") and ":" in line:
                        k, v = line[1:].split(":", 1)
                        vars_map[k.strip()] = v.strip().rstrip(";")
        except Exception:
            pass
    c_mid = boost_vibrancy(vars_map.get("primary", ""), "#22d3ee")
    c_mid2 = boost_vibrancy(vars_map.get("secondary", ""), "#a855f7")
    c_peak = boost_vibrancy(vars_map.get("tertiary", ""), "#facc15")
    return c_mid, c_mid2, c_peak

def build_bars_svg(vals, c_mid, c_mid2, c_peak):
    half = len(vals) // 2
    arranged = list(reversed(vals[:half])) + vals[half:]
    n = len(arranged)
    step_x = WIDTH / float(n + 1)
    bar_w = 3.2
    center_idx = (n - 1) / 2.0

    lines = []
    for i, v in enumerate(arranged):
        x = (i + 1) * step_x
        dist_ratio = abs(i - center_idx) / center_idx
        center_att = 0.04 + 0.96 * (dist_ratio ** 1.35)
        edge_att = min(1.0, (i / 10.0), ((n - 1 - i) / 10.0))
        gain_v = min(1.0, (v / 100.0) ** 0.52 * 1.2)
        amp = max(2.0, gain_v * (MID_Y - 6) * center_att * edge_att)
        lines.append(f'<line x1="{x:.1f}" y1="{MID_Y - amp:.1f}" x2="{x:.1f}" y2="{MID_Y + amp:.1f}"/>')

    return f'''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="{NS}" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" preserveAspectRatio="none">
  <defs>
    <linearGradient id="barGrad" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="{HEIGHT}">
      <stop offset="0%" stop-color="{c_peak}"/>
      <stop offset="25%" stop-color="{c_mid2}"/>
      <stop offset="50%" stop-color="{c_mid}"/>
      <stop offset="75%" stop-color="{c_mid2}"/>
      <stop offset="100%" stop-color="{c_peak}"/>
    </linearGradient>
  </defs>
  <g opacity="0.3" stroke="url(#barGrad)" stroke-width="{bar_w:.1f}" stroke-linecap="round">
    {''.join(lines)}
  </g>
</svg>'''

def atomic_write(path, content):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, path)

def main():
    cava_cfg = tempfile.NamedTemporaryFile(mode="w", suffix=".conf", delete=False)
    cava_cfg.write(f"""
[general]
framerate = 12
bars = {BARS}
sensitivity = 350
sleep_timer = 3

[smoothing]
monstercat = 1
waves = 0

[output]
method = raw
raw_target = /dev/stdout
data_format = ascii
ascii_max_range = 100
""")
    cava_cfg.close()

    proc = None
    def cleanup(*_):
        if proc and proc.poll() is None:
            proc.terminate()
        if os.path.exists(cava_cfg.name):
            os.unlink(cava_cfg.name)
        sys.exit(0)

    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)

    c_mid, c_mid2, c_peak = load_matugen_vibrant()
    init_svg = "/tmp/eww_cava_0.svg"
    atomic_write(init_svg, build_bars_svg([0] * BARS, c_mid, c_mid2, c_peak))
    print(init_svg, flush=True)

    proc = subprocess.Popen(["cava", "-p", cava_cfg.name], stdout=subprocess.PIPE, text=True)
    frame_count = 0
    last_zero = False

    try:
        for line in proc.stdout:
            parts = [int(x) for x in line.strip().split(";") if x.isdigit()]
            if len(parts) != BARS:
                continue

            # 静音时只写一次归零帧，不再每秒重写 24 次 SVG 触发 GTK 重绘
            if max(parts) == 0:
                if last_zero:
                    continue
                last_zero = True
            else:
                last_zero = False

            frame_count += 1
            if frame_count % 72 == 0:
                c_mid, c_mid2, c_peak = load_matugen_vibrant()

            slot = frame_count % 2
            target_svg = f"/tmp/eww_cava_{slot}.svg"
            atomic_write(target_svg, build_bars_svg(parts, c_mid, c_mid2, c_peak))
            print(target_svg, flush=True)
    finally:
        cleanup()

if __name__ == "__main__":
    main()
