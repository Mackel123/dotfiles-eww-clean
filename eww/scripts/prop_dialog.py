#!/usr/bin/env python3
import sys, json, html, gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GdkPixbuf

if len(sys.argv) < 5:
    sys.exit(1)

title_arg, img_path, rows_json, prev_json = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
rows = json.loads(rows_json)
prev = json.loads(prev_json)

win = Gtk.Window(title=title_arg)
win.set_default_size(500, 640)
win.set_border_width(18)

vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
win.add(vbox)

header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
if img_path:
    try:
        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(img_path, 56, 56, True)
        header.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
        win.set_icon(pb)
    except Exception:
        pass

lbl_title = Gtk.Label()
lbl_title.set_markup(f"<span size='large' weight='bold'>{html.escape(title_arg)}</span>")
lbl_title.set_xalign(0)
header.pack_start(lbl_title, True, True, 0)
vbox.pack_start(header, False, False, 0)

vbox.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 0)

grid = Gtk.Grid()
grid.set_column_spacing(18)
grid.set_row_spacing(5)

for idx, (k, v) in enumerate(rows):
    if not k and not v:
        spacer = Gtk.Label(label="")
        grid.attach(spacer, 0, idx, 2, 1)
        continue
    lbl_k = Gtk.Label()
    lbl_k.set_markup(f"<b>{html.escape(k)}</b>")
    lbl_k.set_xalign(0)
    lbl_k.set_yalign(0)

    lbl_v = Gtk.Label(label=v)
    lbl_v.set_xalign(0)
    lbl_v.set_yalign(0)
    lbl_v.set_selectable(True)
    lbl_v.set_line_wrap(True)

    grid.attach(lbl_k, 0, idx, 1, 1)
    grid.attach(lbl_v, 1, idx, 1, 1)

vbox.pack_start(grid, False, False, 0)

if prev.get("mode") in ("image", "text"):
    vbox.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 0)
    lbl_prev_hdr = Gtk.Label()
    lbl_prev_hdr.set_markup("<b>Preview</b>")
    lbl_prev_hdr.set_xalign(0)
    vbox.pack_start(lbl_prev_hdr, False, False, 0)

    frame = Gtk.Frame()
    frame.set_shadow_type(Gtk.ShadowType.IN)

    if prev["mode"] == "image":
        try:
            pb_prev = GdkPixbuf.Pixbuf.new_from_file_at_scale(prev["data"], 440, 210, True)
            img_prev = Gtk.Image.new_from_pixbuf(pb_prev)
            img_prev.set_margin_top(8)
            img_prev.set_margin_bottom(8)
            frame.add(img_prev)
        except Exception as e:
            frame.add(Gtk.Label(label=f"Image preview unavailable: {e}"))
    elif prev["mode"] == "text":
        scroll = Gtk.ScrolledWindow()
        scroll.set_min_content_height(160)
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        tv = Gtk.TextView()
        tv.set_editable(False)
        tv.set_cursor_visible(False)
        tv.set_monospace(True)
        tv.set_left_margin(10)
        tv.set_right_margin(10)
        tv.set_top_margin(8)
        tv.set_bottom_margin(8)
        tv.get_buffer().set_text(prev["data"])
        scroll.add(tv)
        frame.add(scroll)

    vbox.pack_start(frame, True, True, 0)

btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
btn_close = Gtk.Button(label="Close")
btn_close.connect("clicked", lambda _: Gtk.main_quit())
btn_box.pack_end(btn_close, False, False, 0)
vbox.pack_end(btn_box, False, False, 0)

win.connect("destroy", Gtk.main_quit)
win.show_all()
Gtk.main()

