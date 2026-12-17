#!/usr/bin/env python3
import sys, os, json, shutil, base64, subprocess, gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk

if len(sys.argv) < 2:
    sys.exit(1)

b64_list = json.loads(sys.argv[1])
paths = [base64.b64decode(item).decode("utf-8") for item in b64_list if item]
paths = [p for p in paths if os.path.exists(p)]
if not paths:
    sys.exit(1)

desktop_dir = os.path.expanduser("~/Desktop")
default_name = os.path.splitext(os.path.basename(paths[0]))[0] if len(paths) == 1 else "Archive"

win = Gtk.Window(title="CompressArchive")
win.set_default_size(460, 290)
win.set_border_width(18)

vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
win.add(vbox)

lbl_hdr = Gtk.Label()
lbl_hdr.set_markup(f"<span size='large' weight='bold'>    Compress {len(paths)} Item(s)</span>")
lbl_hdr.set_xalign(0)
vbox.pack_start(lbl_hdr, False, False, 0)

grid = Gtk.Grid()
grid.set_column_spacing(14)
grid.set_row_spacing(10)

# 1. 归档文件名
lbl_name = Gtk.Label(label="Archive Name:")
lbl_name.set_xalign(0)
entry_name = Gtk.Entry()
entry_name.set_text(default_name)
entry_name.set_hexpand(True)
grid.attach(lbl_name, 0, 0, 1, 1)
grid.attach(entry_name, 1, 0, 1, 1)

# 2. 压缩格式选择
lbl_fmt = Gtk.Label(label="Format:")
lbl_fmt.set_xalign(0)
combo_fmt = Gtk.ComboBoxText()
for fmt in ["zip", "tar.gz", "tar", "7z", "rar"]:
    combo_fmt.append_text(fmt)
combo_fmt.set_active(0)
grid.attach(lbl_fmt, 0, 1, 1, 1)
grid.attach(combo_fmt, 1, 1, 1, 1)

# 3. 加密密码（留空则不加密）
lbl_pwd = Gtk.Label(label="Password (Optional):")
lbl_pwd.set_xalign(0)
entry_pwd = Gtk.Entry()
entry_pwd.set_visibility(False)
entry_pwd.set_placeholder_text("Leave empty for no encryption")
grid.attach(lbl_pwd, 0, 2, 1, 1)
grid.attach(entry_pwd, 1, 2, 1, 1)

# 4. 加密文件名选项（针对 7z / rar）
chk_headers = Gtk.CheckButton(label="Encrypt file names (7z / rar)")
grid.attach(chk_headers, 1, 3, 1, 1)

vbox.pack_start(grid, True, True, 0)

lbl_err = Gtk.Label()
lbl_err.set_xalign(0)
vbox.pack_start(lbl_err, False, False, 0)

def do_compress(_btn):
    name = entry_name.get_text().strip() or "Archive"
    fmt = combo_fmt.get_active_text()
    pwd = entry_pwd.get_text()
    enc_names = chk_headers.get_active()

    out_file = os.path.join(desktop_dir, f"{name}.{fmt}")
    rel_names = [os.path.basename(p) for p in paths]

    cmd = []
    if fmt == "zip":
        if not shutil.which("zip"):
            lbl_err.set_markup("<span foreground='#f38ba8'>Missing 'zip' package (sudo pacman -S zip)</span>")
            return
        cmd = ["zip", "-r"]
        if pwd:
            cmd.extend(["-P", pwd])
        cmd.append(out_file)
        cmd.extend(rel_names)
    elif fmt == "tar":
        cmd = ["tar", "-cf", out_file] + rel_names
    elif fmt == "tar.gz":
        cmd = ["tar", "-czf", out_file] + rel_names
    elif fmt == "7z":
        bin_7z = shutil.which("7z") or shutil.which("7zz")
        if not bin_7z:
            lbl_err.set_markup("<span foreground='#f38ba8'>Missing '7zip' package (sudo pacman -S 7zip)</span>")
            return
        cmd = [bin_7z, "a"]
        if pwd:
            cmd.append(f"-p{pwd}")
            if enc_names:
                cmd.append("-mhe=on")
        cmd.append(out_file)
        cmd.extend(rel_names)
    elif fmt == "rar":
        if not shutil.which("rar"):
            lbl_err.set_markup("<span foreground='#f38ba8'>Missing 'rar' package (sudo pacman -S rar)</span>")
            return
        cmd = ["rar", "a", "-ep1"]
        if pwd:
            cmd.append(f"-hp{pwd}" if enc_names else f"-p{pwd}")
        cmd.append(out_file)
        cmd.extend(rel_names)

    if pwd and fmt in ("tar", "tar.gz"):
        lbl_err.set_markup("<span foreground='#f38ba8'>Note: tar/tar.gz does not support native password; use zip/7z/rar.</span>")
        return

    res = subprocess.run(cmd, cwd=desktop_dir, capture_output=True, text=True)
    if res.returncode != 0:
        lbl_err.set_markup(f"<span foreground='#f38ba8'>Failed: {res.stderr.strip()[:80]}</span>")
        return

    subprocess.run(["eww", "poll", "desktop_items"], stderr=subprocess.DEVNULL)
    subprocess.run(["eww", "update", "selected_list=[]"], stderr=subprocess.DEVNULL)
    Gtk.main_quit()

btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
btn_cancel = Gtk.Button(label="Cancel")
btn_cancel.connect("clicked", lambda _: Gtk.main_quit())
btn_ok = Gtk.Button(label="Compress")
btn_ok.connect("clicked", do_compress)
btn_box.pack_end(btn_ok, False, False, 0)
btn_box.pack_end(btn_cancel, False, False, 0)
vbox.pack_end(btn_box, False, False, 0)

win.connect("destroy", Gtk.main_quit)
win.show_all()
Gtk.main()

