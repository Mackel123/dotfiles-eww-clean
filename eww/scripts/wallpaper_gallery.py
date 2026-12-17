#!/usr/bin/env python3
import os, random, hashlib, subprocess, threading, gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib

# 修改为你的实际壁纸目录
WALLPAPER_DIR = os.path.expanduser("~/Pictures/Wallpaper")
CACHE_DIR = os.path.expanduser("~/.cache/eww_wall_thumbs")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")

os.makedirs(CACHE_DIR, exist_ok=True)

def apply_wallpaper(img_path):
    if not img_path or not os.path.exists(img_path):
        return
    quickpaper = os.path.expanduser("~/.config/quickshell/quickpaper/commands.sh")
    if os.access(quickpaper, os.X_OK):
        subprocess.Popen(["bash", quickpaper, img_path], start_new_session=True)
        return
    subprocess.Popen(
        ["awww", "img", img_path, "--transition-type", "grow", "--transition-fps", "60"],
        start_new_session=True
    )
    subprocess.Popen(["matugen", "image", img_path], start_new_session=True)

def get_cached_thumb(img_path):
    """根据原图路径与修改时间计算唯一缓存文件名，命中则直接秒读，未命中则生成缓存"""
    try:
        mtime = os.path.getmtime(img_path)
    except OSError:
        mtime = 0
    key = hashlib.md5(f"{img_path}_{mtime}".encode("utf-8")).hexdigest()
    thumb_path = os.path.join(CACHE_DIR, f"{key}.png")

    if os.path.exists(thumb_path):
        try:
            return GdkPixbuf.Pixbuf.new_from_file(thumb_path)
        except Exception:
            pass

    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(img_path, 165, 100, True)
    if pb:
        pb.savev(thumb_path, "png", [], [])
    return pb

images = []
if os.path.isdir(WALLPAPER_DIR):
    for root, _dirs, files in os.walk(WALLPAPER_DIR):
        for f in sorted(files):
            if f.lower().endswith(IMAGE_EXTS):
                images.append(os.path.join(root, f))

colors = {
    "surface": "#181825",
    "surface_container": "#1e1e2e",
    "on_surface": "#cdd6f4",
    "primary": "#89b4fa",
}
scss_path = os.path.expanduser("~/.config/eww/colors.scss")
if os.path.exists(scss_path):
    try:
        with open(scss_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("$") and ":" in line:
                    k, v = line[1:].split(":", 1)
                    k, v = k.strip(), v.strip().rstrip(";")
                    if k in colors:
                        colors[k] = v
    except Exception:
        pass
css_data = f"""
window {{
    background-color: {colors['surface']};
    color: {colors['on_surface']};
}}
button {{
    background-image: none;
    background-color: transparent;
    border: none;
    box-shadow: none;
    border-radius: 8px;
    padding: 6px;
    color: {colors['on_surface']};
}}
button:hover {{
    background-color: rgba(137, 180, 250, 0.20);
}}
button.rand-btn {{
    background-image: none;
    background-color: {colors['primary']};
    border: 1px solid {colors['primary']};
    padding: 7px 14px;
}}
button.rand-btn label {{
    color: {colors['surface']};
    font-weight: bold;
}}
button.rand-btn:hover {{
    background-color: {colors['primary']};
    border: 1px solid {colors['primary']};
}}
button.rand-btn:hover label {{
    color: {colors['surface']};
}}
""".encode("utf-8")

css_provider = Gtk.CssProvider()
css_provider.load_from_data(css_data)   # <-- 样式定义必须写在这一行的上面

Gtk.StyleContext.add_provider_for_screen(
    Gdk.Screen.get_default(), css_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
)

win = Gtk.Window(title="WallpaperGallery")
win.set_default_size(780, 520)
win.set_border_width(14)

vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
win.add(vbox)

top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
lbl_info = Gtk.Label()
lbl_info.set_markup(f"<b>Wallpaper Gallery</b>  <span alpha='70%'>({len(images)} images in {WALLPAPER_DIR})</span>")
lbl_info.set_xalign(0)
top_bar.pack_start(lbl_info, True, True, 0)

btn_rand = Gtk.Button(label="    Random Wallpaper")
def on_random(_btn):
    if images:
        apply_wallpaper(random.choice(images))
        Gtk.main_quit()
btn_rand.connect("clicked", on_random)
top_bar.pack_end(btn_rand, False, False, 0)
vbox.pack_start(top_bar, False, False, 0)

scroll = Gtk.ScrolledWindow()
scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
flow = Gtk.FlowBox()
flow.set_valign(Gtk.Align.START)
flow.set_max_children_per_line(4)
flow.set_min_children_per_line(3)
flow.set_selection_mode(Gtk.SelectionMode.NONE)
flow.set_row_spacing(10)
flow.set_column_spacing(10)
scroll.add(flow)
vbox.pack_start(scroll, True, True, 0)

def on_pick(path):
    apply_wallpaper(path)
    Gtk.main_quit()

def load_thumbnails():
    for path in images:
        try:
            pb = get_cached_thumb(path)
            if pb:
                GLib.idle_add(add_thumb_button, path, pb)
        except Exception:
            continue

def add_thumb_button(path, pb):
    btn = Gtk.Button()
    btn.set_tooltip_text(os.path.basename(path))
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    img = Gtk.Image.new_from_pixbuf(pb)
    lbl = Gtk.Label(label=os.path.basename(path))
    lbl.set_max_width_chars(18)
    lbl.set_ellipsize(3)
    box.pack_start(img, False, False, 0)
    box.pack_start(lbl, False, False, 0)
    btn.add(box)
    btn.connect("clicked", lambda _, p=path: on_pick(p))
    flow.add(btn)
    btn.show_all()
    return False

threading.Thread(target=load_thumbnails, daemon=True).start()

win.connect("key-press-event", lambda _, e: Gtk.main_quit() if e.keyval == Gdk.KEY_Escape else None)
win.connect("destroy", Gtk.main_quit)
win.show_all()
Gtk.main()

