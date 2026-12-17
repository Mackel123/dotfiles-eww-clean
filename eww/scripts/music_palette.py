#!/usr/bin/env python3
"""Derive a visible Material-style gradient pair from album artwork."""
import sys, subprocess, re, colorsys, json

FALLBACK = {
    "c1": "#f5a97f", "c2": "#cba6f7",
    "c1d": "#3b302c", "c2d": "#332d3c",
    "on_gradient": "#17181c",
}

def hexc(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(x))) for x in rgb)

def lift(rgb, value=0.60, min_sat=0.34):
    r, g, b = (x / 255 for x in rgb)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if s > 0.08:
        s = max(s, min_sat)
    v = min(0.82, max(v, value))
    rr, gg, bb = colorsys.hsv_to_rgb(h, s, v)
    return rr * 255, gg * 255, bb * 255

def mix(rgb, target, k):
    return tuple(rgb[i] * (1 - k) + target[i] * k for i in range(3))

def main():
    if len(sys.argv) < 2:
        print(json.dumps(FALLBACK)); return
    art = sys.argv[1]
    try:
        out = subprocess.check_output([
            "magick", art + "[0]", "-resize", "64x64", "-colors", "8",
            "-format", "%c", "histogram:info:-"
        ], text=True, stderr=subprocess.DEVNULL)
    except Exception:
        print(json.dumps(FALLBACK)); return

    cands = []
    for line in out.splitlines():
        m = re.search(r"^\s*(\d+):.*#([0-9A-Fa-f]{6})", line)
        if not m:
            continue
        count = int(m.group(1)); hx = m.group(2)
        rgb = tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))
        h, s, v = colorsys.rgb_to_hsv(*(x / 255 for x in rgb))
        lum = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255
        cands.append(dict(count=count, rgb=rgb, hsv=(h, s, v), lum=lum))
    if not cands:
        print(json.dumps(FALLBACK)); return
    valid = [c for c in cands if 0.16 < c["lum"] < 0.93] or cands

    def midness(x):
        return 1 - min(1, abs(x["lum"] - 0.52) * 2)

    c1 = max(valid, key=lambda c: (c["count"] ** 0.25) * (0.35 + c["hsv"][1]) * (0.45 + midness(c)))

    def dist(a, b):
        return sum((a[i] - b[i]) ** 2 for i in range(3)) ** 0.5 / 441.67

    def hdiff(a, b):
        d = abs(a - b); return min(d, 1 - d)

    c2 = max(valid, key=lambda c: dist(c1["rgb"], c["rgb"]) *
             (0.25 + 1.8 * hdiff(c1["hsv"][0], c["hsv"][0])) *
             (0.40 + c["hsv"][1]) * (c["count"] ** 0.10))
    # If the cover has no real hue contrast, fall back to the panel accent.
    if dist(c1["rgb"], c2["rgb"]) < 0.13 or hdiff(c1["hsv"][0], c2["hsv"][0]) < 0.07:
        c2 = {"rgb": (168, 199, 250), "lum": 0.76, "hsv": (0.59, 0.33, 0.98)}

    c1v = lift(c1["rgb"], 0.58, 0.36)
    c2v = lift(c2["rgb"], 0.64, 0.36)
    bg = (11, 13, 17)
    luma_c1 = (0.2126 * c1v[0] + 0.7152 * c1v[1] + 0.0722 * c1v[2]) / 255
    luma_c2 = (0.2126 * c2v[0] + 0.7152 * c2v[1] + 0.0722 * c2v[2]) / 255
    on_grad = "#0d1b2a" if (luma_c1 + luma_c2) / 2 > 0.55 else "#ffffff"

    print(json.dumps({
        "c1": hexc(c1v), "c2": hexc(c2v),
        "c1d": hexc(mix(c1v, bg, 0.68)), "c2d": hexc(mix(c2v, bg, 0.68)),
        "on_gradient": on_grad,
    }))

if __name__ == "__main__":
    main()
