"""Overlay Test: can EasyWorship 2009 scripture sit on top of a motion video?

This is only a test program. It tries two methods:

  A "See-through"  : EasyWorship's projector window is made see-through where
                     its background colour is, and the video sits behind it.
  B "Copy words"   : the video covers EasyWorship, and a copy of EasyWorship's
                     words (background removed) is drawn on top of the video.

STOP always puts everything back the way it was.
"""
import atexit
import ctypes
import os
import platform
import sys
import time
import traceback
import tkinter as tk
from ctypes import wintypes
from tkinter import filedialog, messagebox, ttk

APP_NAME = "Overlay Test"


def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def setup_vlc_path():
    for folder in (os.path.join(base_dir(), "vlc"), r"C:\Program Files\VideoLAN\VLC"):
        lib = os.path.join(folder, "libvlc.dll")
        if os.path.isfile(lib):
            os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
            os.environ["PYTHON_VLC_LIB_PATH"] = lib
            os.environ["VLC_PLUGIN_PATH"] = os.path.join(folder, "plugins")
            try:
                os.add_dll_directory(folder)
            except Exception:
                pass
            return folder
    return None


setup_vlc_path()
vlc = None
VLC_ERROR = ""
try:
    import vlc
except Exception as exc:
    VLC_ERROR = str(exc)

# ---------------------------------------------------------------- Windows API
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

H = wintypes.HANDLE
ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _sig(dll, name, restype, *argtypes):
    f = getattr(dll, name)
    f.restype = restype
    f.argtypes = list(argtypes)
    return f


I, B, D, W = ctypes.c_int, wintypes.BOOL, wintypes.DWORD, wintypes.HWND
EnumWindows = _sig(user32, "EnumWindows", B, ENUMPROC, wintypes.LPARAM)
IsWindow = _sig(user32, "IsWindow", B, W)
IsWindowVisible = _sig(user32, "IsWindowVisible", B, W)
IsIconic = _sig(user32, "IsIconic", B, W)
GetWindowRect = _sig(user32, "GetWindowRect", B, W, ctypes.POINTER(wintypes.RECT))
GetClassNameW = _sig(user32, "GetClassNameW", I, W, wintypes.LPWSTR, I)
GetWindowTextW = _sig(user32, "GetWindowTextW", I, W, wintypes.LPWSTR, I)
GetWindowThreadProcessId = _sig(user32, "GetWindowThreadProcessId", D, W, ctypes.POINTER(D))
GetWindowLongW = _sig(user32, "GetWindowLongW", wintypes.LONG, W, I)
SetWindowLongW = _sig(user32, "SetWindowLongW", wintypes.LONG, W, I, wintypes.LONG)
SetLayeredWindowAttributes = _sig(user32, "SetLayeredWindowAttributes", B, W, D, wintypes.BYTE, D)
SetWindowPos = _sig(user32, "SetWindowPos", B, W, W, I, I, I, I, wintypes.UINT)
RedrawWindow = _sig(user32, "RedrawWindow", B, W, ctypes.c_void_p, H, wintypes.UINT)
GetAncestor = _sig(user32, "GetAncestor", W, W, wintypes.UINT)
GetDC = _sig(user32, "GetDC", H, W)
ReleaseDC = _sig(user32, "ReleaseDC", I, W, H)
PrintWindow = _sig(user32, "PrintWindow", B, W, H, wintypes.UINT)
CreateCompatibleDC = _sig(gdi32, "CreateCompatibleDC", H, H)
CreateDIBSection = _sig(gdi32, "CreateDIBSection", H, H, ctypes.POINTER(BITMAPINFOHEADER),
                        wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), H, D)
SelectObject = _sig(gdi32, "SelectObject", H, H, H)
DeleteObject = _sig(gdi32, "DeleteObject", B, H)
DeleteDC = _sig(gdi32, "DeleteDC", B, H)
BitBlt = _sig(gdi32, "BitBlt", B, H, I, I, I, I, H, I, I, D)
GetPixel = _sig(gdi32, "GetPixel", D, H, I, I)
OpenProcess = _sig(kernel32, "OpenProcess", H, D, B, D)
CloseHandle = _sig(kernel32, "CloseHandle", B, H)
QueryFullProcessImageNameW = _sig(kernel32, "QueryFullProcessImageNameW", B, H, D,
                                  wintypes.LPWSTR, ctypes.POINTER(D))

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x8
WS_EX_TRANSPARENT = 0x20
WS_EX_TOOLWINDOW = 0x80
WS_EX_LAYERED = 0x80000
WS_EX_NOACTIVATE = 0x08000000
LWA_COLORKEY = 1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40
HWND_TOPMOST = -1
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
PW_RENDERFULLCONTENT = 2  # Windows 8.1 and newer

# Background colours: name -> (red, green, blue)
COLOURS = {"Black": (0, 0, 0), "Pure green": (0, 255, 0), "Pure magenta": (255, 0, 255), "Pure blue": (0, 0, 255)}


def colorref(rgb):
    r, g, b = rgb
    return r | (g << 8) | (b << 16)


def hexcolour(rgb):
    return "#%02x%02x%02x" % rgb


def set_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def get_monitors():
    found = []
    proc_type = ctypes.WINFUNCTYPE(B, H, H, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def callback(hmon, hdc, rect, lparam):
        r = rect.contents
        found.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True

    user32.EnumDisplayMonitors(None, None, proc_type(callback), 0)
    return found


def process_name(pid):
    handle = OpenProcess(0x1000, False, pid)  # query limited information
    if not handle:
        return "?"
    try:
        buf = ctypes.create_unicode_buffer(520)
        size = D(520)
        if QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return "?"
    finally:
        CloseHandle(handle)


def window_rect(hwnd):
    r = wintypes.RECT()
    GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def list_windows(monitor):
    """Visible windows of other programs that cover part of the given screen."""
    mx, my, mw, mh = monitor
    me = os.getpid()
    out = []

    def callback(hwnd, lparam):
        if not IsWindowVisible(hwnd) or IsIconic(hwnd):
            return True
        pid = D()
        GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == me:
            return True
        x, y, w, h = window_rect(hwnd)
        ow = max(0, min(x + w, mx + mw) - max(x, mx))
        oh = max(0, min(y + h, my + mh) - max(y, my))
        cover = (ow * oh) / float(mw * mh or 1)
        if cover < 0.2:
            return True
        cls = ctypes.create_unicode_buffer(256)
        title = ctypes.create_unicode_buffer(256)
        GetClassNameW(hwnd, cls, 256)
        GetWindowTextW(hwnd, title, 256)
        if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return True
        out.append({
            "hwnd": hwnd, "cls": cls.value, "title": title.value, "proc": process_name(pid.value),
            "rect": (x, y, w, h), "cover": cover,
            "ex": GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF,
        })
        return True

    EnumWindows(ENUMPROC(callback), 0)
    return out


def best_window(windows):
    """EasyWorship first, then whatever covers the most of the screen."""
    if not windows:
        return -1
    def score(w):
        name = (w["proc"] + " " + w["title"]).lower()
        return (("easyworship" in name) or ("ew" == w["proc"].lower()[:2]), w["cover"])
    return max(range(len(windows)), key=lambda i: score(windows[i]))


class Grabber:
    """Copies the picture of one window into memory, even while it is covered."""

    def __init__(self, width, height):
        self.w, self.h = width, height
        header = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        screen = GetDC(None)
        self.dc = CreateCompatibleDC(screen)
        self.bits = ctypes.c_void_p()
        self.bmp = CreateDIBSection(screen, ctypes.byref(header), 0, ctypes.byref(self.bits), None, 0)
        ReleaseDC(None, screen)
        if not self.bmp:
            raise OSError("Not enough memory to copy the window")
        self.old = SelectObject(self.dc, self.bmp)

    def grab(self, hwnd):
        return bool(PrintWindow(hwnd, self.dc, PW_RENDERFULLCONTENT))

    def data(self):
        return ctypes.string_at(self.bits, self.w * self.h * 4)

    def share_of(self, rgb):
        """Rough share (0..1) of sampled pixels that are exactly this colour."""
        raw = self.data()
        want = bytes((rgb[2], rgb[1], rgb[0]))
        total = hit = 0
        step = 4 * 97
        for i in range(0, len(raw) - 3, step):
            total += 1
            hit += raw[i:i + 3] == want
        return hit / float(total or 1)

    def save_bmp(self, path):
        size = self.w * self.h * 4
        header = BITMAPINFOHEADER(40, self.w, -self.h, 1, 32, 0, size, 0, 0, 0, 0)
        with open(path, "wb") as f:
            f.write(b"BM" + (54 + size).to_bytes(4, "little") + bytes(4) + (54).to_bytes(4, "little"))
            f.write(bytes(header))
            f.write(self.data())

    def close(self):
        SelectObject(self.dc, self.old)
        DeleteObject(self.bmp)
        DeleteDC(self.dc)


def screen_pixel(x, y):
    dc = GetDC(None)
    mem = Grabber(1, 1)
    try:
        BitBlt(mem.dc, 0, 0, 1, 1, dc, x, y, SRCCOPY | CAPTUREBLT)
        raw = mem.data()
        return raw[2], raw[1], raw[0]
    finally:
        mem.close()
        ReleaseDC(None, dc)


class Overlay:
    """Does the real work for both methods. Used by the app and the self-test."""

    def __init__(self, root):
        self.root = root
        self.mode = None
        self.target = None
        self.saved_ex = None
        self.grabber = None
        self.video_win = None
        self.words_win = None
        self.words_frame = None
        self.player = None
        self.instance = None
        self.key = (0, 0, 0)
        self.grabs = 0
        self.grab_fails = 0
        self.grab_ms = 0.0
        self.share = 0.0
        self.job = None

    def _window(self, monitor, bg):
        x, y, w, h = monitor
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=bg)
        win.geometry("%dx%d+%d+%d" % (w, h, x, y))
        frame = tk.Frame(win, bg=bg)
        frame.pack(fill="both", expand=True)
        win.deiconify()
        win.update()
        hwnd = GetAncestor(frame.winfo_id(), 2)  # the real top-level window
        ex = GetWindowLongW(hwnd, GWL_EXSTYLE)
        SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        return win, frame, hwnd

    def start(self, mode, target, monitor, key, video=None, colour_fill=None):
        self.stop()
        if not IsWindow(target):
            raise RuntimeError("That window is gone. Press 'Find windows' again.")
        self.mode, self.target, self.key = mode, target, key
        self.grabs = self.grab_fails = 0

        self.video_win, video_frame, self.video_hwnd = self._window(monitor, colour_fill or "black")
        if video:
            if self.instance is None:
                self.instance = vlc.Instance("--no-video-title-show", "--quiet")
            self.player = self.instance.media_player_new()
            self.player.set_hwnd(video_frame.winfo_id())
            media = self.instance.media_new(video)
            media.add_option(":no-audio")
            media.add_option(":input-repeat=65535")
            self.player.set_media(media)
            self.player.play()

        if mode == "A":
            ex = GetWindowLongW(target, GWL_EXSTYLE)
            self.saved_ex = ex
            SetWindowLongW(target, GWL_EXSTYLE, ex | WS_EX_LAYERED)
            if not SetLayeredWindowAttributes(target, colorref(key), 255, LWA_COLORKEY):
                err = ctypes.get_last_error()
                self.stop()
                raise RuntimeError("Windows would not make that window see-through (error %d)." % err)
        else:
            _, _, w, h = window_rect(target)
            self.grabber = Grabber(w, h)
            self.words_win, self.words_frame, self.words_hwnd = self._window(monitor, hexcolour(key))
            ex = GetWindowLongW(self.words_hwnd, GWL_EXSTYLE)
            SetWindowLongW(self.words_hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT)
            SetLayeredWindowAttributes(self.words_hwnd, colorref(key), 255, LWA_COLORKEY)
        self._arrange()
        self._tick(0)

    def _arrange(self):
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
        if self.mode == "A":
            # EasyWorship on top, video directly underneath it.
            SetWindowPos(self.target, HWND_TOPMOST, 0, 0, 0, 0, flags)
            SetWindowPos(self.video_hwnd, self.target, 0, 0, 0, 0, flags)
        else:
            SetWindowPos(self.video_hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
            SetWindowPos(self.words_hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)

    def _tick(self, count):
        if not self.mode:
            return
        delay = 500
        try:
            if not IsWindow(self.target):
                self.stop()
                return
            if count % 4 == 0:
                self._arrange()
            if self.mode == "B":
                delay = 150
                began = time.perf_counter()
                if self.grabber.grab(self.target):
                    self.grabs += 1
                    if count % 20 == 0:
                        self.share = self.grabber.share_of(self.key)
                    hwnd = self.words_frame.winfo_id()
                    dc = GetDC(hwnd)
                    BitBlt(dc, 0, 0, self.grabber.w, self.grabber.h, self.grabber.dc, 0, 0, SRCCOPY)
                    ReleaseDC(hwnd, dc)
                else:
                    self.grab_fails += 1
                self.grab_ms = (time.perf_counter() - began) * 1000.0
        except Exception:
            traceback.print_exc()
        self.job = self.root.after(delay, self._tick, count + 1)

    def stop(self):
        if self.job:
            self.root.after_cancel(self.job)
            self.job = None
        if self.mode == "A" and self.saved_ex is not None and IsWindow(self.target):
            SetWindowLongW(self.target, GWL_EXSTYLE, self.saved_ex)
            if not self.saved_ex & WS_EX_TOPMOST:
                SetWindowPos(self.target, -2, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            RedrawWindow(self.target, None, None, 0x1 | 0x4 | 0x80 | 0x400)
        self.saved_ex = None
        self.mode = None
        if self.player:
            self.player.stop()
            self.player.release()
            self.player = None
        for win in (self.words_win, self.video_win):
            if win:
                win.destroy()
        self.words_win = self.video_win = self.words_frame = None
        if self.grabber:
            self.grabber.close()
            self.grabber = None


class App:
    def __init__(self, root):
        self.root = root
        self.video = None
        self.monitors = []
        self.windows = []
        self.results = []
        self.overlay = Overlay(root)
        atexit.register(self.safe_stop)

        root.title(APP_NAME)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda e: self.stop())
        f = ttk.Frame(root, padding=12)
        f.grid()

        def label(row, text):
            ttk.Label(f, text=text, font=("Segoe UI", 10, "bold")).grid(row=row, column=0, sticky="w", pady=(8, 2))

        label(0, "1. Choose a motion video")
        ttk.Button(f, text="Choose video...", command=self.choose).grid(row=1, column=0, sticky="w")
        self.video_label = ttk.Label(f, text="No video chosen", wraplength=420)
        self.video_label.grid(row=2, column=0, sticky="w")

        label(3, "2. Projector screen")
        self.screen_box = ttk.Combobox(f, state="readonly", width=60)
        self.screen_box.grid(row=4, column=0, sticky="w")
        self.screen_box.bind("<<ComboboxSelected>>", lambda e: self.find_windows())

        label(5, "3. EasyWorship's projector window (show a scripture first)")
        self.window_box = ttk.Combobox(f, state="readonly", width=60)
        self.window_box.grid(row=6, column=0, sticky="w")
        ttk.Button(f, text="Find windows again", command=self.refresh).grid(row=7, column=0, sticky="w", pady=4)

        label(8, "4. Background colour of the scripture in EasyWorship")
        self.colour_box = ttk.Combobox(f, state="readonly", values=list(COLOURS), width=20)
        self.colour_box.current(0)
        self.colour_box.grid(row=9, column=0, sticky="w")

        label(10, "5. Try both methods")
        row = ttk.Frame(f)
        row.grid(row=11, column=0, sticky="ew")
        for i, (text, mode) in enumerate((("TEST A (see-through)", "A"), ("TEST B (copy words)", "B"))):
            tk.Button(row, text=text, bg="#1e8e3e", fg="white", font=("Segoe UI", 11, "bold"),
                      width=21, height=2, command=lambda m=mode: self.start(m)).grid(row=0, column=i, padx=(0, 8))
        tk.Button(f, text="STOP  (Esc)", bg="#c5221f", fg="white", font=("Segoe UI", 11, "bold"),
                  height=2, command=self.stop).grid(row=12, column=0, sticky="ew", pady=8)
        self.status = ttk.Label(f, text="Ready.", wraplength=420)
        self.status.grid(row=13, column=0, sticky="w")
        ttk.Button(f, text="Save report", command=self.report).grid(row=14, column=0, sticky="w", pady=(8, 0))
        self.refresh()
        self.tick()

    def refresh(self):
        self.monitors = get_monitors()
        labels, pick = [], 0
        for i, (x, y, w, h) in enumerate(self.monitors):
            main = x == 0 and y == 0
            labels.append("Screen %d: %dx%d %s" % (i + 1, w, h, "(laptop)" if main else "(projector)"))
            if not main:
                pick = i
        self.screen_box["values"] = labels
        self.screen_box.current(pick)
        self.find_windows()

    def find_windows(self):
        self.windows = list_windows(self.monitors[self.screen_box.current()])
        self.window_box["values"] = ["%s - %s [%s]" % (w["proc"], w["title"] or "(no title)", w["cls"])
                                     for w in self.windows]
        best = best_window(self.windows)
        if best >= 0:
            self.window_box.current(best)
        else:
            self.window_box.set("")

    def choose(self):
        path = filedialog.askopenfilename(title="Choose a motion video", filetypes=[
            ("Videos", "*.mp4 *.mkv *.avi *.mov *.wmv *.m4v *.webm"), ("All files", "*.*")])
        if path:
            self.video = path
            self.video_label.configure(text=os.path.basename(path))

    def start(self, mode):
        if not self.video:
            messagebox.showinfo(APP_NAME, "Choose a video first.")
            return
        idx = self.window_box.current()
        if idx < 0:
            messagebox.showinfo(APP_NAME, "No window found on that screen. Show a scripture live in "
                                          "EasyWorship, then press 'Find windows again'.")
            return
        mon = self.monitors[self.screen_box.current()]
        if mon[0] == 0 and mon[1] == 0:
            if not messagebox.askyesno(APP_NAME, "This is your laptop screen, it will be covered. Continue?"):
                return
        key = COLOURS[self.colour_box.get()]
        try:
            self.overlay.start(mode, self.windows[idx]["hwnd"], mon, key, self.video)
            self.results.append("Test %s started, colour %s" % (mode, self.colour_box.get()))
        except Exception as exc:
            self.results.append("Test %s FAILED: %s" % (mode, exc))
            self.overlay.stop()
            messagebox.showerror(APP_NAME, str(exc))
        self.root.after(300, self.root.focus_force)

    def tick(self):
        o = self.overlay
        if o.mode == "A":
            self.status.configure(text="TEST A running. Look at the projector. Change the scripture in EasyWorship.")
        elif o.mode == "B":
            self.status.configure(text="TEST B running. Copies: %d ok, %d failed, %.0f ms each, background %.0f%%."
                                  % (o.grabs, o.grab_fails, o.grab_ms, o.share * 100))
        else:
            self.status.configure(text="Ready.")
        self.root.after(500, self.tick)

    def stop(self):
        o = self.overlay
        if o.mode == "B":
            self.results.append("Test B: ok=%d failed=%d ms=%.0f background=%.2f"
                                % (o.grabs, o.grab_fails, o.grab_ms, o.share))
        o.stop()

    def safe_stop(self):
        try:
            self.overlay.stop()
        except Exception:
            pass

    def report(self):
        self.stop()
        self.find_windows()
        folder = os.path.join(os.path.expanduser("~"), "Desktop", "OverlayTestReport")
        os.makedirs(folder, exist_ok=True)
        lines = ["Windows: " + platform.platform(), "Screens: %s" % self.monitors, "", "Windows on projector:"]
        for w in self.windows:
            lines.append("  %s | %s | %s | %s | ex=0x%08x" % (w["proc"], w["title"], w["cls"], w["rect"], w["ex"]))
        idx = self.window_box.current()
        if idx >= 0:
            _, _, ww, wh = self.windows[idx]["rect"]
            g = Grabber(ww, wh)
            try:
                ok = g.grab(self.windows[idx]["hwnd"])
                lines.append("Copy of selected window: %s, background=%.2f"
                             % (ok, g.share_of(COLOURS[self.colour_box.get()])))
                g.save_bmp(os.path.join(folder, "easyworship-copy.bmp"))
            finally:
                g.close()
        lines += [""] + self.results
        with open(os.path.join(folder, "report.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        messagebox.showinfo(APP_NAME, "Saved in the OverlayTestReport folder on your Desktop.")

    def close(self):
        self.stop()
        self.root.destroy()


# ------------------------------------------------ automatic check (build only)
def fake_easyworship():
    """A stand-in for EasyWorship's projector window: black with a white block."""
    set_dpi_aware()
    root = tk.Tk()
    root.title("EasyWorship fake output")
    root.overrideredirect(True)
    x, y, w, h = get_monitors()[0]
    root.geometry("%dx%d+%d+%d" % (w, h, x, y))
    root.configure(bg="black")
    tk.Frame(root, bg="white").place(relx=0.3, rely=0.4, relwidth=0.4, relheight=0.2)
    root.attributes("-topmost", True)
    root.after(60000, root.destroy)
    root.mainloop()


def selftest():
    """Runs both methods on a fake window, with plain red standing in for video."""
    import subprocess
    out = os.path.join(base_dir(), "selftest.txt")
    lines, passed = [], True
    child = None
    try:
        if vlc is None or vlc.Instance("--quiet") is None:
            raise RuntimeError("VLC engine not found: " + VLC_ERROR)
        cmd = [sys.executable, "--fake"] if getattr(sys, "frozen", False) else [sys.executable, __file__, "--fake"]
        child = subprocess.Popen(cmd)
        root = tk.Tk()
        root.withdraw()
        mon = get_monitors()[0]
        # The trimmed video engine must still decode mp4 and mkv.
        data = os.environ.get("OVERLAY_TESTDATA", "")
        for name in ("sample.mp4", "sample.mkv"):
            win = tk.Toplevel(root)
            win.geometry("320x240+0+0")
            win.update()
            inst = vlc.Instance("--quiet")
            player = inst.media_player_new()
            player.set_hwnd(win.winfo_id())
            player.set_media(inst.media_new(os.path.join(data, name)))
            player.play()
            end = time.time() + 3
            while time.time() < end:
                root.update()
                time.sleep(0.02)
            size, at = player.video_get_size(), player.get_time()
            good = size == (320, 240) and at > 500
            passed &= good
            lines.append("%s: size=%s time=%s %s" % (name, size, at, "OK" if good else "NOT OK"))
            player.stop()
            player.release()
            win.destroy()

        def wait(seconds):
            end = time.time() + seconds
            while time.time() < end:
                root.update()
                time.sleep(0.02)

        target = None
        for _ in range(100):
            wait(0.2)
            found = [w for w in list_windows(mon) if w["title"] == "EasyWorship fake output"]
            if found:
                target = found[0]["hwnd"]
                break
        if not target:
            raise RuntimeError("fake window not found")
        wait(1)
        bg = (mon[0] + mon[2] // 10, mon[1] + mon[3] // 4)
        words = (mon[0] + mon[2] // 2, mon[1] + mon[3] // 2)
        lines.append("before: bg=%s words=%s" % (screen_pixel(*bg), screen_pixel(*words)))
        overlay = Overlay(root)
        for mode in ("A", "B"):
            overlay.start(mode, target, mon, (0, 0, 0), colour_fill="#ff0000")
            wait(2)
            got_bg, got_words = screen_pixel(*bg), screen_pixel(*words)
            ok = got_bg == (255, 0, 0) and got_words == (255, 255, 255)
            passed &= ok
            lines.append("%s: bg=%s words=%s grabs=%d fails=%d %s"
                         % (mode, got_bg, got_words, overlay.grabs, overlay.grab_fails, "OK" if ok else "NOT OK"))
            overlay.stop()
            wait(1)
            back = screen_pixel(*bg)
            passed &= back == (0, 0, 0)
            lines.append("after stop %s: bg=%s" % (mode, back))
        root.destroy()
    except Exception:
        passed = False
        lines.append(traceback.format_exc())
    finally:
        if child:
            child.kill()
    with open(out, "w", encoding="utf-8") as f:
        f.write(("PASS\n" if passed else "FAIL\n") + "\n".join(lines) + "\n")
    return 0 if passed else 1


def main():
    set_dpi_aware()
    if "--fake" in sys.argv:
        fake_easyworship()
        return
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    root = tk.Tk()
    if vlc is None:
        messagebox.showerror(APP_NAME, "The video engine (VLC) was not found.\n\n" + VLC_ERROR)
        return
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
