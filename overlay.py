r"""
Image Overlay - always-on-top, semi-transparent image viewer.

Run:  python overlay.py
- Drag the image with the left mouse button to place it anywhere.
- Use the < and > buttons to switch images, or the hotkeys (Ctrl+Shift+Left / Right at first, Windows only).
  They work while a game has focus; change or clear them in the settings window.
- Click the gear button (or right-click the image) for settings (opacity, size,
  add/remove/rename images). The settings window is a normal window, not always-on-top.
- Add a whole folder at once (run inside the folder):  python overlay.py --add
  or:  python overlay.py --add "C:\path\to\folder"     or:  python overlay.py --add *.png
- Add images from a terminal:  python overlay.py --add pic1.png "C:\pics\pic2.jpg"
  (works while the overlay is running; it appears within a second)
- PNG/GIF work out of the box. For JPG/WEBP/BMP also run:  pip install pillow
- Works on top of Unishade and other always-on-top overlays (Windows): the image stays above them,
  and clicking or dragging it never takes focus away from the game.
"""
import copy
import json
import os
import sys
import tkinter as tk
from tkinter import filedialog, simpledialog

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

FROZEN = getattr(sys, "frozen", False)  # True when running as the built .exe
APP_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
CONFIG = os.path.join(APP_DIR, "overlay_config.json")
# images baked into the .exe by build.py live here (read-only)
BUNDLE = os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "bundled")
DEFAULTS = {"images": [], "opacity": 0.6, "index": 0, "size": 300, "right": None, "y": 20,
            # Ctrl+Shift+Left / Ctrl+Shift+Right; change them in the settings window
            "hotkeys": {"prev": {"vk": 0x25, "mods": ["Ctrl", "Shift"]},
                        "next": {"vk": 0x27, "mods": ["Ctrl", "Shift"]}}}


# ---------- staying above Unishade (Windows only) ----------
# Unishade draws the game with effects in its own always-on-top window, and puts that window back on top whenever the
# game comes in front of it, which buries any other always-on-top window. It also hides the effects while a window
# other than the game has focus. So the overlay never takes focus when clicked, and puts itself back on top whenever
# another window covers it.
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetWindow.restype = wintypes.HWND
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _user32.SetWindowPos.restype = wintypes.BOOL

    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_APPWINDOW = 0x00040000
    WS_EX_NOACTIVATE = 0x08000000
    GW_HWNDPREV = 3
    HWND_TOPMOST = wintypes.HWND(-1)
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010

    def _rect(hwnd):
        r = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(r))
        return r

    def _covered(hwnd):
        """True when a visible window above this one overlaps it."""
        mine = _rect(hwnd)
        above = _user32.GetWindow(hwnd, GW_HWNDPREV)
        for _ in range(1000):  # the z-order can change while it is walked
            if not above:
                return False
            if _user32.IsWindowVisible(above):
                r = _rect(above)
                if r.left < mine.right and mine.left < r.right and r.top < mine.bottom and mine.top < r.bottom:
                    return True
            above = _user32.GetWindow(above, GW_HWNDPREV)
        return False

    def keep_above_overlays(hwnd):
        # Tk can rebuild the window's styles, such as when the opacity changes, so they are checked every time.
        style = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        wanted = (style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
        if wanted != style:
            _user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, wanted)
        if _covered(hwnd):
            _user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    _user32.MapVirtualKeyW.restype = wintypes.UINT
    _user32.GetKeyNameTextW.argtypes = [ctypes.c_long, wintypes.LPWSTR, ctypes.c_int]

    def key_down(vk):
        return bool(_user32.GetAsyncKeyState(vk) & 0x8000)

    def _system_key_name(vk):
        scan = _user32.MapVirtualKeyW(vk, 0)
        buf = ctypes.create_unicode_buffer(64)
        if scan and _user32.GetKeyNameTextW(scan << 16, buf, 64):
            return buf.value
        return f"Key {vk}"
else:
    def keep_above_overlays(hwnd):
        pass

    def key_down(vk):
        return False

    def _system_key_name(vk):
        return f"Key {vk}"


# ---------- hotkeys ----------
# Keys are read for the whole system, so they work while the game has focus. They are not taken from the game:
# it still sees the key, as with any overlay that reads keys this way.
HOTKEYS = sys.platform == "win32"
MODS = (("Ctrl", (0x11,)), ("Shift", (0x10,)), ("Alt", (0x12,)), ("Win", (0x5B, 0x5C)))
MOD_VKS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}
MOUSE_VKS = {0x01, 0x02, 0x04, 0x05, 0x06}
KEY_NAMES = {0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down", 0x21: "Page Up", 0x22: "Page Down",
             0x24: "Home", 0x23: "End", 0x2D: "Insert", 0x2E: "Delete", 0x20: "Space", 0x0D: "Enter",
             0x09: "Tab", 0x08: "Backspace", 0x1B: "Esc", 0x13: "Pause", 0x91: "Scroll Lock"}


def key_name(vk):
    if vk in KEY_NAMES:
        return KEY_NAMES[vk]
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x60 <= vk <= 0x69:
        return f"Num {vk - 0x60}"
    return _system_key_name(vk)


def hotkey_text(hk):
    return "+".join(hk["mods"] + [key_name(hk["vk"])]) if hk else "None"


def held_mods():
    return [name for name, vks in MODS if any(key_down(v) for v in vks)]


def hotkey_down(hk):
    # The modifiers must match exactly, so Shift+Right does not also fire Ctrl+Shift+Right.
    return key_down(hk["vk"]) and held_mods() == [m for m, _ in MODS if m in hk["mods"]]


def load_cfg():
    cfg = copy.deepcopy(DEFAULTS)
    manifest = {}
    try:
        with open(os.path.join(BUNDLE, "manifest.json"), "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        pass
    for k in ("opacity", "size", "hotkeys"):  # starting values from the build
        if manifest.get(k) is not None:
            cfg[k] = manifest[k]
    try:
        with open(CONFIG, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    bundled = [{"path": os.path.join(BUNDLE, i["file"]), "name": i["name"], "bundled": True}
               for i in manifest.get("images", [])]
    user = [i for i in cfg.get("images", []) if not i.get("bundled")]
    cfg["images"] = bundled + user
    return cfg


def save_cfg(cfg):
    data = dict(cfg)
    data["images"] = [i for i in cfg["images"] if not i.get("bundled")]  # bundled ones reload from the exe
    try:
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


def mtime():
    try:
        return os.path.getmtime(CONFIG)
    except OSError:
        return 0


IMG_EXT = (".png", ".gif", ".jpg", ".jpeg", ".webp", ".bmp")


def natural_key(s):
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def expand(paths):
    """Folders -> every image inside (sorted 1,2,10), wildcards like *.png -> matches."""
    import glob
    out = []
    for p in paths or ["."]:
        if os.path.isdir(p):
            files = [os.path.join(p, f) for f in os.listdir(p) if f.lower().endswith(IMG_EXT)]
            out += sorted(files, key=natural_key)
        elif any(c in p for c in "*?["):
            out += sorted(glob.glob(p), key=natural_key)
        else:
            out.append(p)
    return out


def add_images_cli(paths):
    cfg = load_cfg()
    known = {it["path"] for it in cfg["images"]}
    added = 0
    for p in expand(paths):
        p = os.path.abspath(p)
        if not os.path.isfile(p):
            print(f"Skipped (not found): {p}")
        elif p in known:
            print(f"Already added: {p}")
        else:
            cfg["images"].append({"path": p, "name": os.path.splitext(os.path.basename(p))[0]})
            known.add(p)
            added += 1
    save_cfg(cfg)
    print(f"Added {added} image(s). A running overlay picks them up within a second.")


class Overlay:
    def __init__(self):
        self.cfg = load_cfg()

        self.root = tk.Tk()
        self.root.title("Image Overlay")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", self.cfg["opacity"])
        self.root.configure(bg="black")

        self.canvas = tk.Canvas(self.root, bg="black", highlightthickness=0)
        self.canvas.pack()

        self.bar = tk.Frame(self.canvas, bg="black")
        for text, cmd in (("◀", self.prev), ("▶", self.next), ("⚙", self.open_settings), ("✕", self.quit)):
            tk.Button(self.bar, text=text, command=cmd, bg="black", fg="white",
                      activebackground="#333", activeforeground="white",
                      relief="flat", width=3, bd=0).pack(side="left", padx=2)

        self.canvas.bind("<Button-1>", self.drag_start)
        self.canvas.bind("<B1-Motion>", self.drag_move)
        self.canvas.bind("<ButtonRelease-1>", lambda e: self.save())
        self.canvas.bind("<Button-3>", lambda e: self.open_settings())  # right-click = settings
        self.settings = None
        self.photo = None
        self.render()
        self.last_mtime = mtime()
        self.root.after(1000, self.poll)
        self.stay_on_top()
        self.capturing = None  # (action, label, keys to ignore) while a new hotkey is being set
        self.held = set()      # actions whose hotkey is down, so holding it switches only once
        if HOTKEYS:
            self.root.after(30, self.poll_hotkeys)

    # ---------- persistence ----------
    def save(self):
        save_cfg(self.cfg)
        self.last_mtime = mtime()

    def poll(self):
        """Pick up images added from the command line while the overlay is running."""
        m = mtime()
        if m != self.last_mtime:
            self.last_mtime = m
            self.cfg["images"] = load_cfg()["images"]
            self.render()
            if self.settings and self.settings.winfo_exists() and hasattr(self, "refresh_list"):
                self.refresh_list()
        self.root.after(1000, self.poll)

    def stay_on_top(self):
        """Stay above Unishade's effects window and other always-on-top windows, without taking focus."""
        try:
            keep_above_overlays(int(self.root.wm_frame(), 16))
        except (tk.TclError, ValueError, OSError):
            pass
        self.root.after(200, self.stay_on_top)

    # ---------- hotkeys ----------
    def poll_hotkeys(self):
        try:
            if self.capturing:
                self.capture_step()
            else:
                for action, fn in (("prev", self.prev), ("next", self.next)):
                    hk = self.cfg.get("hotkeys", {}).get(action)
                    down = bool(hk) and hotkey_down(hk)
                    if down and action not in self.held:
                        fn()
                    (self.held.add if down else self.held.discard)(action)
        finally:
            self.root.after(30, self.poll_hotkeys)

    def start_capture(self, action, label):
        # Keys already down, such as the click on "Set", are ignored until they are let go.
        ignore = {vk for vk in range(1, 256) if key_down(vk)}
        self.capturing = (action, label, ignore)
        label.config(text="Press a key...  (Esc cancels)")

    def end_capture(self, action, label):
        self.capturing = None
        self.held.add(action)  # the new key is still down: don't switch images right away
        if label.winfo_exists():
            label.config(text=hotkey_text(self.cfg["hotkeys"].get(action)))

    def capture_step(self):
        action, label, ignore = self.capturing
        down = {vk for vk in range(1, 256) if key_down(vk)}
        ignore &= down
        for vk in sorted(down - ignore - MOD_VKS - MOUSE_VKS):
            if vk != 0x1B:  # Esc cancels
                self.cfg.setdefault("hotkeys", {})[action] = {"vk": vk, "mods": held_mods()}
                self.save()
            self.end_capture(action, label)
            return

    def clear_hotkey(self, action, label):
        self.capturing = None
        self.cfg.setdefault("hotkeys", {})[action] = None
        self.save()
        label.config(text="None")

    # ---------- image handling ----------
    def load_photo(self, path):
        size = int(self.cfg["size"])
        try:
            if HAS_PIL:
                img = Image.open(path)
                img.thumbnail((size, size))
                return ImageTk.PhotoImage(img)
            photo = tk.PhotoImage(file=path)
            factor = max(1, -(-max(photo.width(), photo.height()) // size))
            return photo.subsample(factor) if factor > 1 else photo
        except Exception:
            return None

    def render(self):
        self.canvas.delete("all")
        images = self.cfg["images"]
        self.photo = None
        name = "No images - click the gear to add"
        if images:
            self.cfg["index"] %= len(images)
            item = images[self.cfg["index"]]
            name = item["name"]
            self.photo = self.load_photo(item["path"])
            if self.photo is None:
                name += " (can't open)"

        w = max(self.photo.width() if self.photo else 0, 260)
        h = max(self.photo.height() if self.photo else 0, 110)
        self.canvas.config(width=w, height=h)
        if self.photo:
            self.canvas.create_image(w // 2, h // 2, image=self.photo)
        # name: dark shadow + white text
        self.canvas.create_text(w // 2 + 1, 17, text=name, fill="#222222", font=("Segoe UI", 12, "bold"))
        self.canvas.create_text(w // 2, 16, text=name, fill="white", font=("Segoe UI", 12, "bold"))
        self.canvas.create_window(w // 2, h - 18, window=self.bar)

        self.root.update_idletasks()
        if self.cfg["right"] is None:
            self.cfg["right"] = self.root.winfo_screenwidth() - 20
        x = self.cfg["right"] - w
        self.root.geometry(f"{w}x{h}+{x}+{self.cfg['y']}")

    def prev(self):
        if self.cfg["images"]:
            self.cfg["index"] = (self.cfg["index"] - 1) % len(self.cfg["images"])
            self.render()
            self.save()

    def next(self):
        if self.cfg["images"]:
            self.cfg["index"] = (self.cfg["index"] + 1) % len(self.cfg["images"])
            self.render()
            self.save()

    # ---------- dragging ----------
    def drag_start(self, e):
        self._dx, self._dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def drag_move(self, e):
        x, y = e.x_root - self._dx, e.y_root - self._dy
        self.root.geometry(f"+{x}+{y}")
        self.cfg["right"] = x + self.root.winfo_width()
        self.cfg["y"] = y

    # ---------- settings ----------
    def open_settings(self):
        if self.settings and self.settings.winfo_exists():
            self.settings.lift()
            return
        win = self.settings = tk.Toplevel(self.root)
        win.title("Overlay Settings")  # normal window: not always-on-top
        win.geometry("380x560")
        win.protocol("WM_DELETE_WINDOW", lambda: (setattr(self, "capturing", None), win.destroy()))

        tk.Label(win, text="Transparency (low = more see-through)").pack(anchor="w", padx=10, pady=(10, 0))
        op = tk.Scale(win, from_=0.1, to=1.0, resolution=0.05, orient="horizontal",
                      command=self.set_opacity)
        op.set(self.cfg["opacity"])
        op.pack(fill="x", padx=10)

        tk.Label(win, text="Image size (px)").pack(anchor="w", padx=10)
        sz = tk.Scale(win, from_=100, to=900, resolution=10, orient="horizontal")
        sz.set(self.cfg["size"])
        sz.pack(fill="x", padx=10)
        sz.bind("<ButtonRelease-1>", lambda e: self.set_size(sz.get()))

        tk.Label(win, text="Images").pack(anchor="w", padx=10, pady=(8, 0))
        lb = tk.Listbox(win, height=8, exportselection=False)
        lb.pack(fill="both", expand=True, padx=10)

        def refresh():
            lb.delete(0, "end")
            for it in self.cfg["images"]:
                lb.insert("end", it["name"])

        def add():
            types = [("Images", "*.png *.gif *.jpg *.jpeg *.webp *.bmp" if HAS_PIL else "*.png *.gif")]
            for p in filedialog.askopenfilenames(parent=win, filetypes=types):
                self.cfg["images"].append({"path": p, "name": os.path.splitext(os.path.basename(p))[0]})
            refresh()
            self.render()
            self.save()

        def remove():
            sel = lb.curselection()
            if sel:
                del self.cfg["images"][sel[0]]
                refresh()
                self.render()
                self.save()

        def rename():
            sel = lb.curselection()
            if sel:
                item = self.cfg["images"][sel[0]]
                new = simpledialog.askstring("Rename", "Display name:", initialvalue=item["name"], parent=win)
                if new:
                    item["name"] = new
                    refresh()
                    self.render()
                    self.save()

        row = tk.Frame(win)
        row.pack(pady=10)
        tk.Button(row, text="Add images", command=add).pack(side="left", padx=4)
        tk.Button(row, text="Rename", command=rename).pack(side="left", padx=4)
        tk.Button(row, text="Remove", command=remove).pack(side="left", padx=4)

        tk.Label(win, text="Hotkeys (work while the game is focused)" if HOTKEYS else "Hotkeys (Windows only)").pack(
            anchor="w", padx=10)
        keys = tk.Frame(win)
        keys.pack(fill="x", padx=10, pady=(2, 10))
        for r, (action, title) in enumerate((("prev", "Previous image"), ("next", "Next image"))):
            tk.Label(keys, text=title, width=14, anchor="w").grid(row=r, column=0, sticky="w")
            shown = tk.Label(keys, text=hotkey_text(self.cfg.get("hotkeys", {}).get(action)),
                             width=20, anchor="w", relief="sunken")
            shown.grid(row=r, column=1, padx=4, pady=2)
            state = "normal" if HOTKEYS else "disabled"
            tk.Button(keys, text="Set", state=state,
                      command=lambda a=action, l=shown: self.start_capture(a, l)).grid(row=r, column=2, padx=2)
            tk.Button(keys, text="Clear", state=state,
                      command=lambda a=action, l=shown: self.clear_hotkey(a, l)).grid(row=r, column=3, padx=2)
        self.refresh_list = refresh
        refresh()

    def set_opacity(self, v):
        self.cfg["opacity"] = float(v)
        self.root.attributes("-alpha", self.cfg["opacity"])
        self.save()

    def set_size(self, v):
        self.cfg["size"] = int(v)
        self.render()
        self.save()

    def quit(self):
        self.save()
        self.root.destroy()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--add":
        add_images_cli(sys.argv[2:])
    else:
        Overlay().root.mainloop()
