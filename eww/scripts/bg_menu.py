#!/usr/bin/env python3
import os, re, subprocess, gi, sys, json, base64
gi.require_version('Gtk', '3.0')
gi.require_version('GtkLayerShell', '0.1')
from gi.repository import Gtk, Gdk, GtkLayerShell # noqa: E402, F401

provider = Gtk.CssProvider()
Gtk.StyleContext.add_provider_for_screen(
    Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
)

def _hex_to_rgba(value: str, alpha: str):
    h = value.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return None
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return None
    return f"rgba({r}, {g}, {b}, {alpha})"


def _convert_hex_rgba(text: str) -> str:
    def repl(match):
        converted = _hex_to_rgba(match.group(1), match.group(2))
        return converted or match.group(0)
    return re.sub(r"rgba\(\s*(#[0-9a-fA-F]{3,8})\s*,\s*([0-9.]+)\s*\)", repl, text)


def _extract_menu_css(css_text: str) -> str:
    """Fallback: keep only global and menu/desktop rules from the compiled CSS.

    This keeps the desktop/icon menus styled even if an unrelated part of the
    main eww.scss uses a GTK CSS property that GTK 3 rejects.
    """
    blocks = []
    i = 0
    n = len(css_text)
    while i < n:
        while i < n and css_text[i].isspace():
            i += 1
        start = i
        brace = css_text.find("{", i)
        if brace < 0:
            break
        selector = css_text[start:brace].strip()
        depth = 1
        j = brace + 1
        while j < n and depth:
            if css_text[j] == "{":
                depth += 1
            elif css_text[j] == "}":
                depth -= 1
            j += 1
        block = css_text[start:j].strip()
        if selector == "*" or selector.startswith("button") or any(
            token in selector
            for token in ("menu", "ctx-", "desktop-", "icon-", "window")
        ):
            blocks.append(block)
        i = j
    return "\n".join(blocks)


def reload_theme():
    eww_dir = os.path.expanduser("~/.config/eww")
    scss_path = os.path.join(eww_dir, "eww.scss")

    raw_vars = {}
    for color_path in (
        os.path.join(eww_dir, "colors.scss"),
        os.path.join(eww_dir, "panel-colors.scss"),
    ):
        if not os.path.exists(color_path):
            continue
        with open(color_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("$") and ":" in line:
                    key, value = line.split(":", 1)
                    raw_vars[key.strip()] = value.strip().rstrip(";")

    resolved = {}
    resolving = set()

    def resolve_var(name: str) -> str:
        token = "$" + name
        if token in resolved:
            return resolved[token]
        if token in resolving:
            return token
        raw = raw_vars.get(token)
        if raw is None:
            return token
        resolving.add(token)

        def rgba_repl(match):
            inner = resolve_var(match.group(1))
            converted = _hex_to_rgba(inner, match.group(2))
            return converted or match.group(0)

        raw = re.sub(
            r"rgba\(\s*\$([A-Za-z0-9_-]+)\s*,\s*([0-9.]+)\s*\)",
            rgba_repl,
            raw,
        )
        raw = re.sub(
            r"\$([A-Za-z0-9_-]+)",
            lambda m: resolve_var(m.group(1)),
            raw,
        )
        raw = _convert_hex_rgba(raw)
        resolving.discard(token)
        resolved[token] = raw
        return raw

    if not os.path.exists(scss_path):
        return

    with open(scss_path, "r", encoding="utf-8") as f:
        css_text = f.read()

    # The menu process only needs variables and rules from the main file; the
    # imported page styles are not relevant for the desktop/icon menus.
    css_text = re.sub(r'@import\s+["\'].*?["\'];', "", css_text)
    css_text = re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)
    css_text = re.sub(r"(?m)(?<!:)//.*$", "", css_text)
    css_text = re.sub(
        r"\$([A-Za-z0-9_-]+)",
        lambda m: resolve_var(m.group(1)),
        css_text,
    )
    css_text = _convert_hex_rgba(css_text)

    def log_error(message: str) -> None:
        try:
            with open("/tmp/bg_menu_css_error.log", "a", encoding="utf-8") as log:
                log.write(message + "\n")
        except OSError:
            pass

    try:
        provider.load_from_data(css_text.encode("utf-8"))
    except Exception as exc:
        # A single unsupported rule must not make the desktop and icon menus
        # fall back to the default GTK theme. Try only the menu-related rules.
        log_error(f"full stylesheet failed: {exc!r}")
        menu_css = _extract_menu_css(css_text)
        try:
            if not menu_css:
                raise RuntimeError("no menu rules extracted")
            provider.load_from_data(menu_css.encode("utf-8"))
            log_error("recovered using menu-only eww.scss subset")
        except Exception as fallback_exc:
            log_error(f"menu fallback failed: {fallback_exc!r}")
    else:
        try:
            os.unlink("/tmp/bg_menu_css_error.log")
        except OSError:
            pass


reload_theme()
script_dir = os.path.dirname(os.path.abspath(__file__))
active_popups = []

def close_all_popups():
    while active_popups:
        w = active_popups.pop()
        try:
            w.destroy()
        except Exception:
            pass

def make_btn(icon_code, text, callback, has_sub=False):
    btn = Gtk.Button()
    btn.get_style_context().add_class("menu-btn")
    hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    lbl = Gtk.Label(label=f"{icon_code}  {text}")
    lbl.set_xalign(0.0)
    hbox.pack_start(lbl, True, True, 0)
    if has_sub:
        arrow = Gtk.Label(label="\U000f0142")
        arrow.set_xalign(1.0)
        hbox.pack_end(arrow, False, False, 0)
    btn.add(hbox)
    btn.connect("clicked", lambda _: callback())
    return btn

def create_layer_menu(monitor, x, y, items, quit_on_close=False):
    win = Gtk.Window()
    win.get_style_context().add_class("layer-popup-menu")
    visual = win.get_screen().get_rgba_visual()
    if visual:
        win.set_visual(visual)
    win.set_app_paintable(True)

    GtkLayerShell.init_for_window(win)
    if monitor:
        if monitor is not None: GtkLayerShell.set_monitor(win, monitor)
    if monitor is not None: GtkLayerShell.set_monitor(win, monitor)
    GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
    GtkLayerShell.set_namespace(win, "eww-bg-menu")
    GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.EXCLUSIVE if quit_on_close else GtkLayerShell.KeyboardMode.ON_DEMAND)
    GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.TOP, True)
    GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.LEFT, True)
    GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, int(x))
    GtkLayerShell.set_margin(win, GtkLayerShell.Edge.TOP, int(y))

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    box.get_style_context().add_class("menu-box")
    win.add(box)

    for item in items:
        if item == "SEP":
            sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
            sep.get_style_context().add_class("menu-sep")
            box.pack_start(sep, False, False, 0)
        else:
            ico, lbl, cb = item[:3]
            has_sub = item[3] if len(item) > 3 else False
            box.pack_start(make_btn(ico, lbl, cb, has_sub), False, False, 0)

    def on_esc(_, e):
     if e.keyval == Gdk.KEY_Escape:
         close_all_popups()
         if quit_on_close:
             Gtk.main_quit()

    win.connect("key-press-event", on_esc)
    if quit_on_close:
        seen_focus = {"value": False}
        def on_focus_in(_win, _event):
            seen_focus["value"] = True
            return False
        def on_focus_out(_win, _event):
            if not seen_focus["value"]:
                return False
            if len(active_popups) <= 1:
                Gtk.main_quit()
            return False
        win.connect("focus-in-event", on_focus_in)
        win.connect("focus-out-event", on_focus_out)
    win.show_all()
    active_popups.append(win)
    return win
 
def set_sort_mode(mode):
    close_all_popups()
    with open(os.path.expanduser("~/.cache/eww_sort_mode"), "w", encoding="utf-8") as f:
        f.write(mode)
    subprocess.Popen(["eww", "--no-daemonize", "poll", "desktop_items"], stderr=subprocess.DEVNULL)

def toggle_desktop_icons():
    close_all_popups()
    res = subprocess.run(["eww", "--no-daemonize", "active-windows"], capture_output=True, text=True)
    if "desktop_icons" in res.stdout:
        subprocess.Popen(["eww", "--no-daemonize", "close", "desktop_icons"], stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["eww", "--no-daemonize", "open", "desktop_icons"], stderr=subprocess.DEVNULL)

def confirm_empty_trash():
    close_all_popups()
    py_confirm = """
import subprocess, gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk

dlg = Gtk.MessageDialog(
    title="ConfirmDialog",
    message_type=Gtk.MessageType.WARNING,
    buttons=Gtk.ButtonsType.OK_CANCEL,
    text="Empty Trash?"
)
dlg.format_secondary_text("All items in the Trash will be permanently deleted.")
resp = dlg.run()
dlg.destroy()
if resp == Gtk.ResponseType.OK:
    subprocess.run(["gio", "trash", "--empty"])
"""
    subprocess.Popen(["python3", "-c", py_confirm], start_new_session=True)

def get_selected_b64_list(fallback_b64):
    res = subprocess.run(["eww", "--no-daemonize", "get", "selected_list"], capture_output=True, text=True)
    try:
        lst = json.loads(res.stdout.strip() or "[]")
    except Exception:
        lst = []
    if fallback_b64 not in lst:
        lst = [fallback_b64]
        subprocess.run(["eww", "--no-daemonize", "update", f"selected_list={json.dumps(lst)}"], stderr=subprocess.DEVNULL)
    return lst

def open_icon_menu(b64, menu_x, menu_y):
    # Clamp icon menu to screen (the icon list can scroll inside a bounded window).
    menu_x = int(menu_x)
    menu_y = int(menu_y)
    try:
        screen = Gdk.Screen.get_default()
        screen_height = screen.get_height()
        screen_width = screen.get_width()
        menu_y = min(menu_y, max(0, screen_height - 560))
        menu_x = min(menu_x, max(0, screen_width - 200))
    except Exception:
        pass
    reload_theme()
    lst = get_selected_b64_list(b64)
    lst_json = json.dumps(lst)
    file_path = base64.b64decode(b64).decode("utf-8")
    lower = file_path.lower()

    is_image = os.path.isfile(file_path) and lower.endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"))
    archive_exts = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".7z", ".rar")
    is_archive = os.path.isfile(file_path) and lower.endswith(archive_exts)

    def run_and_exit(cmd):
        close_all_popups()
        subprocess.Popen(cmd, start_new_session=True)
        Gtk.main_quit()

    def open_archive_ext_submenu():
        while len(active_popups) > 1:
            active_popups.pop().destroy()
        sub = []
        if is_archive:
            sub.extend([
                ("\U000f024b", "Extract to Folder", lambda: run_and_exit([os.path.join(script_dir, "archive_tools.py"), "extract_folder", lst_json])),
                ("\U000f0256", "Extract Each to Folder", lambda: run_and_exit([os.path.join(script_dir, "archive_tools.py"), "extract_each", lst_json])),
                ("\U000f0208", "Archive Preview", lambda: run_and_exit([os.path.join(script_dir, "archive_preview.py"), b64])),
                "SEP",
            ])
        sub.extend([
            ("\U000f05c4", "Quick Compress (.zip)", lambda: run_and_exit([os.path.join(script_dir, "archive_tools.py"), "quick_zip", lst_json])),
            ("\U000f05c4", "Quick Compress (.tar.gz)", lambda: run_and_exit([os.path.join(script_dir, "archive_tools.py"), "quick_tar.gz", lst_json])),
            ("\U000f05c4", "Quick Compress (.7z)", lambda: run_and_exit([os.path.join(script_dir, "archive_tools.py"), "quick_7z", lst_json])),
            ("\U000f05c4", "Quick Compress (.rar)", lambda: run_and_exit([os.path.join(script_dir, "archive_tools.py"), "quick_rar", lst_json])),
        ])
        create_layer_menu(None, min(int(menu_x) + 200, 9999), int(menu_y) + 80, sub, quit_on_close=False)

    items = [
        ("\U000f03cc", "Open", lambda: run_and_exit([os.path.join(script_dir, "menu_action.py"), "open", b64])),
        ("\U000f024b", "Open Location", lambda: run_and_exit([os.path.join(script_dir, "menu_action.py"), "folder", b64])),
        ("\uf489",     "Open in Kitty", lambda: run_and_exit([os.path.join(script_dir, "menu_action.py"), "terminal", b64])),
        "SEP",
    ]

    if is_image:
        items.append(("\U000f02e9", "Set as Wallpaper", lambda: run_and_exit([os.path.join(script_dir, "menu_action.py"), "set_wallpaper", b64])))
    if is_archive:
        items.append(("\U000f0256", "Extract Here", lambda: run_and_exit([os.path.join(script_dir, "archive_tools.py"), "extract_here", lst_json])))

    items.extend([
        ("\U000f05c4", "Compress...", lambda: run_and_exit([os.path.join(script_dir, "select_helper.py"), "compress", b64])),
        ("\U000f01d7", "Archive & Extract", open_archive_ext_submenu, True),
        "SEP",
        ("\U000f018f", "Copy File", lambda: run_and_exit([os.path.join(script_dir, "menu_action.py"), "copy_file", b64])),
        ("\U000f0190", "Duplicate", lambda: run_and_exit([os.path.join(script_dir, "menu_action.py"), "duplicate", b64])),
        ("\U000f0455", "Rename", lambda: run_and_exit([os.path.join(script_dir, "rename_dialog.py"), b64])),
        ("\U000f02fc", "Properties", lambda: run_and_exit([os.path.join(script_dir, "menu_action.py"), "properties", b64])),
        "SEP",
        ("\U000f0a79", "Move to Trash", lambda: run_and_exit([os.path.join(script_dir, "select_helper.py"), "trash_selected", b64])),
         ("\U000f0156", "Close", lambda: (close_all_popups(), Gtk.main_quit())),
    ])

    create_layer_menu(None, int(menu_x), int(menu_y), items, quit_on_close=True)
    Gtk.main()

if len(sys.argv) >= 2 and sys.argv[1] == "icon":
    if len(sys.argv) < 5:
        sys.stderr.write("usage: bg_menu.py icon <base64-path> <menu-x> <menu-y>\n")
        sys.exit(2)
    open_icon_menu(sys.argv[2], sys.argv[3], sys.argv[4])
    sys.exit(0)

def open_desktop_menu(monitor, x, y):
    close_all_popups()
    reload_theme()

    def run_cmd(cmd):
        close_all_popups()
        subprocess.Popen(cmd, start_new_session=True)

    def open_new_submenu():
        while len(active_popups) > 1:
            active_popups.pop().destroy()
        sub_items = [
            ("\U000f024b", "Folder", lambda: run_cmd([os.path.join(script_dir, "new_item.py"), "folder"])),
            ("\U000f0219", "Text Document (.txt)", lambda: run_cmd([os.path.join(script_dir, "new_item.py"), "txt"])),
            ("\U000f0354", "Markdown (.md)", lambda: run_cmd([os.path.join(script_dir, "new_item.py"), "md"])),
            ("\U000f022c", "LibreOffice Writer (.odt)", lambda: run_cmd([os.path.join(script_dir, "new_item.py"), "odt"])),
            ("\U000f021b", "LibreOffice Calc (.xlsx)", lambda: run_cmd([os.path.join(script_dir, "new_item.py"), "xlsx"])),
            ("\U000f0227", "LibreOffice Impress (.pptx)", lambda: run_cmd([os.path.join(script_dir, "new_item.py"), "pptx"])),
        ]
        create_layer_menu(monitor, x + 225, y, sub_items)

    def open_sort_submenu():
        while len(active_popups) > 1:
            active_popups.pop().destroy()
        sort_items = [
            ("\U000f04ba", "Name", lambda: set_sort_mode("name")),
            ("\U000f0520", "Date Modified", lambda: set_sort_mode("modified")),
            ("\U000f04c0", "Size", lambda: set_sort_mode("size")),
            ("\U000f0214", "Type", lambda: set_sort_mode("type")),
        ]
        create_layer_menu(monitor, x + 225, y + 40, sort_items)

    main_items = [
        ("\U000f0752", "New", open_new_submenu, True),
        ("\U000f04ba", "Sort By", open_sort_submenu, True),
        "SEP",
        ("\U000f0192", "Paste to Desktop", lambda: run_cmd([os.path.join(script_dir, "paste_desktop.py")])),
        ("\U000f02e9", "Wallpaper & Theme", lambda: run_cmd([os.path.join(script_dir, "wallpaper_gallery.py")])),
        ("\U000f0208", "Show / Hide Icons", toggle_desktop_icons),
        "SEP",
        ("\U000f024b", "Open Desktop Folder", lambda: run_cmd(["gio", "open", os.path.expanduser("~/Desktop")])),
        ("\uf489",     "Open Kitty Here", lambda: run_cmd(["kitty", "--directory", os.path.expanduser("~/Desktop")])),
        ("\U000f0450", "Refresh Icons", lambda: run_cmd(["eww", "--no-daemonize", "poll", "desktop_items"])),
        ("\U000f0a79", "Empty Trash", confirm_empty_trash),
    ]
    create_layer_menu(monitor, x, y, main_items)

if len(sys.argv) >= 4 and sys.argv[1] == "bg":
    open_desktop_menu(None, int(sys.argv[2]), int(sys.argv[3]))
    Gtk.main()
    sys.exit(0)

def create_bg_window(monitor):
    win = Gtk.Window()
    win.get_style_context().add_class("desktop-bg-win")
    visual = win.get_screen().get_rgba_visual()
    if visual:
        win.set_visual(visual)
    win.set_app_paintable(True)

    GtkLayerShell.init_for_window(win)
    if monitor is not None: GtkLayerShell.set_monitor(win, monitor)
    GtkLayerShell.set_layer(win, GtkLayerShell.Layer.BOTTOM)
    GtkLayerShell.set_namespace(win, "desktop-bg-layer")
    for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
        GtkLayerShell.set_anchor(win, edge, True)

    win.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)

    def on_button_press(_widget, event):
        close_all_popups()
        if event.button == 1:
            subprocess.Popen(["eww", "--no-daemonize", "update", "selected_list=[]"], stderr=subprocess.DEVNULL)
        elif event.button == 3:
            open_desktop_menu(monitor, event.x, event.y)
            return True
        return False

    win.connect("button-press-event", on_button_press)
    win.show_all()

display = Gdk.Display.get_default()
for i in range(display.get_n_monitors()):
    create_bg_window(display.get_monitor(i))

Gtk.main()

