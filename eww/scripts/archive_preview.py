#!/usr/bin/env python3
import sys, os, shutil, base64, tarfile, tempfile, subprocess, gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib

if len(sys.argv) < 2:
    sys.exit(1)

b64 = sys.argv[1]
archive_path = base64.b64decode(b64).decode("utf-8")
if not os.path.isfile(archive_path):
    sys.exit(1)

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
tmpdir = tempfile.mkdtemp(prefix="eww_arc_prev_")

def ask_password(name):
    dlg = Gtk.Dialog(title="PasswordPrompt", flags=0)
    dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
    dlg.set_default_size(340, 110)
    dlg.set_border_width(14)
    box = dlg.get_content_area()
    box.set_spacing(8)
    box.add(Gtk.Label(label=f"Enter password for {name}:"))
    entry = Gtk.Entry()
    entry.set_visibility(False)
    entry.connect("activate", lambda _: dlg.response(Gtk.ResponseType.OK))
    box.add(entry)
    dlg.show_all()
    resp = dlg.run()
    pwd = entry.get_text()
    dlg.destroy()
    return pwd if resp == Gtk.ResponseType.OK else None

entries = []
password = ""
lower = archive_path.lower()
bin_7z = shutil.which("7z") or shutil.which("7zz")

if lower.endswith((".tar", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2")):
    with tarfile.open(archive_path, "r:*") as tf:
        for m in tf.getmembers():
            if m.isfile():
                entries.append((m.name, m.size))
elif bin_7z:
    res = subprocess.run([bin_7z, "l", "-slt", "-p", archive_path], capture_output=True, text=True)
    if "Encrypted = +" in res.stdout or "Wrong password" in res.stderr or "Cannot open encrypted" in res.stderr:
        pwd = ask_password(os.path.basename(archive_path))
        if pwd is None:
            shutil.rmtree(tmpdir, ignore_errors=True)
            sys.exit(0)
        password = pwd
        res = subprocess.run([bin_7z, "l", "-slt", f"-p{password}", archive_path], capture_output=True, text=True)

    cur_path, cur_size, is_folder = "", 0, False
    for line in res.stdout.splitlines():
        if line.startswith("Path = "):
            if cur_path and cur_path != archive_path and not is_folder:
                entries.append((cur_path, cur_size))
            cur_path, cur_size, is_folder = line[7:].strip(), 0, False
        elif line.startswith("Size = "):
            try:
                cur_size = int(line[7:].strip())
            except ValueError:
                cur_size = 0
        elif line.startswith("Folder = +"):
            is_folder = True
    if cur_path and cur_path != archive_path and not is_folder:
        entries.append((cur_path, cur_size))

def extract_member_to_tmp(member_name):
    out_file = os.path.join(tmpdir, member_name)
    if os.path.exists(out_file):
        return out_file
    if lower.endswith((".tar", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2")):
        with tarfile.open(archive_path, "r:*") as tf:
            tf.extract(member_name, path=tmpdir)
        return out_file if os.path.exists(out_file) else None
    elif bin_7z:
        cmd = [bin_7z, "x", "-y", f"-o{tmpdir}", f"-p{password}" if password else "-p", archive_path, member_name]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out_file if os.path.exists(out_file) else None
    return None

win = Gtk.Window(title="ArchivePreview")
win.set_default_size(860, 540)
win.set_border_width(14)

vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
win.add(vbox)

lbl_hdr = Gtk.Label()
lbl_hdr.set_markup(f"<b>    {os.path.basename(archive_path)}</b>  <span alpha='70%'>({len(entries)} files)</span>")
lbl_hdr.set_xalign(0)
vbox.pack_start(lbl_hdr, False, False, 0)

paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
paned.set_position(380)
paned.set_wide_handle(True)
vbox.pack_start(paned, True, True, 0)

# 左侧文件列表
store = Gtk.ListStore(str, str)
for name, sz in entries:
    sz_str = f"{sz / 1024:.1f} KB" if sz >= 1024 else f"{sz} B"
    store.append([name, sz_str])

tree = Gtk.TreeView(model=store)
r1 = Gtk.CellRendererText()
r1.set_property("ellipsize", 3)
col1 = Gtk.TreeViewColumn("File Path", r1, text=0)
col1.set_expand(True)
tree.append_column(col1)

r2 = Gtk.CellRendererText()
col2 = Gtk.TreeViewColumn("Size", r2, text=1)
tree.append_column(col2)

scroll_tree = Gtk.ScrolledWindow()
scroll_tree.set_min_content_width(120)
scroll_tree.add(tree)
paned.pack1(scroll_tree, True, True)

# 右侧预览面板（解锁最小宽度限制，允许自由向左右任意拖动分割线）
prev_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
prev_box.set_margin_left(12)

scroll_img = Gtk.ScrolledWindow()
scroll_img.set_min_content_width(80)
scroll_img.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

img_widget = Gtk.Image()
img_widget.set_valign(Gtk.Align.START)
img_widget.set_halign(Gtk.Align.START)
scroll_img.add(img_widget)

lbl_hint = Gtk.Label(label="Select an image file\nto preview")
lbl_hint.set_justify(Gtk.Justification.CENTER)
lbl_hint.set_ellipsize(3)
prev_box.pack_start(scroll_img, True, True, 0)
prev_box.pack_start(lbl_hint, False, False, 0)
paned.pack2(prev_box, True, True)

# 内存中缓存当前原图 Pixbuf，拖动分割线时零磁盘 I/O 实时流畅缩放
raw_pixbuf = None
resize_timer = [None]
last_rendered_w = [0]

def do_scale_now():
    resize_timer[0] = None
    if raw_pixbuf is None:
        return False
    avail_w = scroll_img.get_allocated_width() - 14
    if avail_w < 50:
        return False
    if avail_w == last_rendered_w[0]:
        return False
    last_rendered_w[0] = avail_w

    orig_w = raw_pixbuf.get_width()
    orig_h = raw_pixbuf.get_height()
    if orig_w <= 0 or orig_h <= 0:
        return False

    target_h = max(1, int(orig_h * (avail_w / float(orig_w))))
    scaled = raw_pixbuf.scale_simple(avail_w, target_h, GdkPixbuf.InterpType.BILINEAR)
    img_widget.set_from_pixbuf(scaled)
    return False

def on_scroll_resize(_widget, _alloc):
    if raw_pixbuf is None:
        return
    if resize_timer[0] is not None:
        GLib.source_remove(resize_timer[0])
    # 16ms (60fps) 防抖顺滑跟手重绘
    resize_timer[0] = GLib.timeout_add(16, do_scale_now)

def on_select(selection):
    global raw_pixbuf
    model, treeiter = selection.get_selected()
    if not treeiter:
        return
    member_name = model[treeiter][0]
    if member_name.lower().endswith(IMAGE_EXTS):
        lbl_hint.set_text("Loading preview...")
        extracted = extract_member_to_tmp(member_name)
        if extracted and os.path.exists(extracted):
            try:
                raw_pixbuf = GdkPixbuf.Pixbuf.new_from_file(extracted)
                last_rendered_w[0] = 0
                do_scale_now()
                lbl_hint.set_text(os.path.basename(member_name))
                return
            except Exception:
                pass
    raw_pixbuf = None
    last_rendered_w[0] = 0
    img_widget.clear()
    lbl_hint.set_text("No image preview\nfor this file type")

scroll_img.connect("size-allocate", on_scroll_resize)
tree.get_selection().connect("changed", on_select)

btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
btn_close = Gtk.Button(label="Close")
btn_close.connect("clicked", lambda _: cleanup())
btn_box.pack_end(btn_close, False, False, 0)
vbox.pack_end(btn_box, False, False, 0)

def cleanup(*_args):
    shutil.rmtree(tmpdir, ignore_errors=True)
    Gtk.main_quit()

win.connect("key-press-event", lambda _, e: cleanup() if e.keyval == Gdk.KEY_Escape else None)
win.connect("destroy", cleanup)
win.show_all()
Gtk.main()

