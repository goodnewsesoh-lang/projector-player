"""Scripture overlay for Projector Player.

Takes a picture of EasyWorship's projector window many times a second, removes
its background colour, and draws the words on top of the live video.
EasyWorship itself is never changed.
"""
import ctypes
import os
import sys
import time
import tkinter as tk
import traceback
from ctypes import wintypes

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


class WordsOverlay:
    """Draws EasyWorship's words (background removed) above the live video window."""

    def __init__(self, root):
        self.root = root
        self.target = None
        self.key = (0, 0, 0)
        self.monitor = None
        self.video_hwnd = None
        self.win = None
        self.frame = None
        self.hwnd = None
        self.grabber = None
        self.active = False
        self.job = None
        self.grabs = self.fails = 0
        self.last_find = 0.0

    @staticmethod
    def find_target(monitor):
        wins = list_windows(monitor)
        pool = [w for w in wins if "easyworship" in w["proc"].lower() or w["cls"] == "TFormMultiLiveOutput"]
        if not pool:
            return None
        return max(pool, key=lambda w: w["cover"])["hwnd"]

    def _make_grabber(self):
        if self.grabber:
            self.grabber.close()
            self.grabber = None
        _, _, w, h = window_rect(self.target)
        self.grabber = Grabber(max(w, 1), max(h, 1))

    def start(self, monitor, video_hwnd, key=(0, 0, 0)):
        self.stop()
        target = self.find_target(monitor)
        if not target:
            return False
        self.target, self.monitor, self.key, self.video_hwnd = target, monitor, key, video_hwnd
        x, y, w, h = monitor
        self.win = tk.Toplevel(self.root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.configure(bg=hexcolour(key))
        self.win.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.frame = tk.Frame(self.win, bg=hexcolour(key))
        self.frame.pack(fill="both", expand=True)
        self.win.deiconify()
        self.win.update()
        self.hwnd = GetAncestor(self.frame.winfo_id(), 2)
        ex = GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        SetWindowLongW(self.hwnd, GWL_EXSTYLE,
                       ex | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TRANSPARENT)
        SetLayeredWindowAttributes(self.hwnd, colorref(key), 255, LWA_COLORKEY)
        self._make_grabber()
        self.active = True
        self.grabs = self.fails = 0
        self._tick(0)
        return True

    def _raise(self):
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
        if self.video_hwnd:
            SetWindowPos(self.video_hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)

    def _tick(self, count):
        if not self.active:
            return
        try:
            if count % 6 == 0:
                self._raise()
            if not IsWindow(self.target):
                # EasyWorship closed or rebuilt its output window: look again.
                if time.time() - self.last_find > 1.0:
                    self.last_find = time.time()
                    found = self.find_target(self.monitor)
                    if found:
                        self.target = found
                        self._make_grabber()
            elif self.grabber.grab(self.target):
                self.grabs += 1
                dc = GetDC(self.frame.winfo_id())
                BitBlt(dc, 0, 0, self.grabber.w, self.grabber.h, self.grabber.dc, 0, 0, SRCCOPY)
                ReleaseDC(self.frame.winfo_id(), dc)
            else:
                self.fails += 1
        except Exception:
            traceback.print_exc()
        self.job = self.root.after(150, self._tick, count + 1)

    def stop(self):
        self.active = False
        if self.job:
            try:
                self.root.after_cancel(self.job)
            except Exception:
                pass
            self.job = None
        if self.win:
            self.win.destroy()
            self.win = self.frame = None
        if self.grabber:
            self.grabber.close()
            self.grabber = None


def fake_easyworship():
    """Stand-in for EasyWorship's output: black with a white block (build check only)."""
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


def overlay_selftest(vlc, data_dir, lines):
    """Build check: mp4/mkv decode, and the overlay shows words over a coloured 'video'."""
    import subprocess
    passed = True
    child = None
    try:
        cmd = [sys.executable, "--fake"] if getattr(sys, "frozen", False) else [sys.executable, sys.argv[0], "--fake"]
        child = subprocess.Popen(cmd)
        root = tk.Tk()
        root.withdraw()
        mon = get_monitors()[0]

        def wait(seconds):
            end = time.time() + seconds
            while time.time() < end:
                root.update()
                time.sleep(0.02)

        for name in ("sample.mp4", "sample.mkv"):
            win = tk.Toplevel(root)
            win.geometry("320x240+0+0")
            win.update()
            inst = vlc.Instance("--quiet")
            player = inst.media_player_new()
            player.set_hwnd(win.winfo_id())
            player.set_media(inst.media_new(os.path.join(data_dir, name)))
            player.play()
            wait(3)
            size, at = player.video_get_size(), player.get_time()
            ok = size == (320, 240) and at > 500
            passed &= ok
            lines.append("%s: size=%s time=%s %s" % (name, size, at, "OK" if ok else "NOT OK"))
            player.stop()
            player.release()
            win.destroy()

        target = None
        for _ in range(100):
            wait(0.2)
            found = [w for w in list_windows(mon) if w["title"] == "EasyWorship fake output"]
            if found:
                target = found[0]["hwnd"]
                break
        if not target:
            raise RuntimeError("fake EasyWorship window not found")
        wait(1)
        bg = (mon[0] + mon[2] // 10, mon[1] + mon[3] // 4)
        words = (mon[0] + mon[2] // 2, mon[1] + mon[3] // 2)
        # A red window stands in for the live video.
        vid = tk.Toplevel(root)
        vid.overrideredirect(True)
        vid.configure(bg="#ff0000")
        vid.geometry("%dx%d+%d+%d" % (mon[2], mon[3], mon[0], mon[1]))
        vid.update()
        vhwnd = GetAncestor(vid.winfo_id(), 2)
        ov = WordsOverlay(root)
        ov.target, ov.monitor = target, mon
        # use the real start path, but point it at the fake window
        ov.find_target = lambda m: target
        started = ov.start(mon, vhwnd)
        wait(2)
        got_bg, got_words = screen_pixel(*bg), screen_pixel(*words)
        ok = started and got_bg == (255, 0, 0) and got_words == (255, 255, 255)
        passed &= ok
        lines.append("overlay: bg=%s words=%s grabs=%d fails=%d %s" % (got_bg, got_words, ov.grabs, ov.fails,
                                                                     "OK" if ok else "NOT OK"))
        ov.stop()
        vid.destroy()
        wait(1)
        back = screen_pixel(*bg)
        passed &= back == (0, 0, 0)
        lines.append("after stop: bg=%s" % (back,))
        root.destroy()
    except Exception:
        passed = False
        lines.append(traceback.format_exc())
    finally:
        if child:
            child.kill()
    return passed
