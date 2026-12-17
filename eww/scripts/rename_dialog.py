#!/usr/bin/env python3
import sys, os, base64, subprocess, gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk

if len(sys.argv) < 2:
    sys.exit(1)

arg = sys.argv[1]
target_path = base64.b64decode(arg).decode("utf-8") if not os.path.exists(arg) else arg
if not os.path.exists(target_path):
    sys.exit(1)

parent_dir = os.path.dirname(target_path)
old_name = os.path.basename(target_path)
is_dir = os.path.isdir(target_path)

win = Gtk.Window(title="RenameItem")
win.set_default_size(380, 130)
win.set_border_width(16)

vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
win.add(vbox)

lbl = Gtk.Label()
lbl.set_markup("<b>Rename to:</b>")
lbl.set_xalign(0)
vbox.pack_start(lbl, False, False, 0)

entry = Gtk.Entry()
entry.set_text(old_name)
vbox.pack_start(entry, False, False, 0)

# 自动选中不含扩展名的主体部分
if not is_dir and "." in old_name and not old_name.startswith("."):
    stem_len = len(os.path.splitext(old_name)[0])
    entry.select_region(0, stem_len)
else:
    entry.select_region(0, -1)

lbl_err = Gtk.Label()
lbl_err.set_xalign(0)
vbox.pack_start(lbl_err, False, False, 0)

def do_rename(*_args):
    new_name = entry.get_text().strip()
    if not new_name or "/" in new_name:
        lbl_err.set_markup("<span foreground='#f38ba8'>Invalid file name.</span>")
        return
    if new_name == old_name:
        Gtk.main_quit()
        return
    new_path = os.path.join(parent_dir, new_name)
    if os.path.exists(new_path):
        lbl_err.set_markup("<span foreground='#f38ba8'>Name already exists!</span>")
        return
    try:
        os.rename(target_path, new_path)
        subprocess.run(["eww", "poll", "desktop_items"], stderr=subprocess.DEVNULL)
        subprocess.run(["eww", "update", "selected_list=[]"], stderr=subprocess.DEVNULL)
        Gtk.main_quit()
    except Exception as e:
        lbl_err.set_markup(f"<span foreground='#f38ba8'>{e}</span>")

entry.connect("activate", do_rename)

btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
btn_cancel = Gtk.Button(label="Cancel")
btn_cancel.connect("clicked", lambda _: Gtk.main_quit())
btn_ok = Gtk.Button(label="Rename")
btn_ok.connect("clicked", do_rename)
btn_box.pack_end(btn_ok, False, False, 0)
btn_box.pack_end(btn_cancel, False, False, 0)
vbox.pack_end(btn_box, False, False, 0)

win.connect("key-press-event", lambda _, e: Gtk.main_quit() if e.keyval == Gdk.KEY_Escape else None)
win.connect("destroy", Gtk.main_quit)
win.show_all()
entry.grab_focus()
Gtk.main()

