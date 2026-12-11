"""Projector Player

A simple Windows video player for church / convention use.

  1. Open the folder that has your videos.
  2. Click a video: it plays (muted) in the PREVIEW on your laptop.
  3. Press SEND LIVE: it plays full screen on the projector (extended screen).
  4. Stop, or let it end: the projector window hides again, so EasyWorship
     shows through as normal.
  5. SEND LIVE + SCRIPTURE (F6): the same, but EasyWorship's words are copied
     on top of the video, so the video becomes the background.

The video engine is VLC (bundled next to the app), so mp4, mkv and most
other formats work on Windows 8.1.
"""
import ctypes
import json
import os
import sys
import time
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP_NAME = "Projector Player"
VIDEO_EXTS = (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".m4v", ".webm", ".mpg", ".mpeg", ".flv", ".ts")


def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def config_path():
    root = os.environ.get("APPDATA") or base_dir()
    folder = os.path.join(root, "ProjectorPlayer")
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        folder = base_dir()
    return os.path.join(folder, "config.json")


def load_config():
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(data):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


def log_error(text):
    try:
        path = os.path.join(os.path.dirname(config_path()), "error.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + text + "\n\n")
    except Exception:
        pass


def setup_vlc_path():
    """Find libvlc: the bundled 'vlc' folder first, then a normal VLC install."""
    candidates = [
        os.path.join(base_dir(), "vlc"),
        r"C:\Program Files\VideoLAN\VLC",
        r"C:\Program Files (x86)\VideoLAN\VLC",
    ]
    for folder in candidates:
        lib = os.path.join(folder, "libvlc.dll")
        if os.path.isfile(lib):
            os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
            os.environ["PYTHON_VLC_LIB_PATH"] = lib
            plugins = os.path.join(folder, "plugins")
            if os.path.isdir(plugins):
                os.environ["VLC_PLUGIN_PATH"] = plugins
            try:
                os.add_dll_directory(folder)
            except Exception:
                pass
            return folder
    return None


VLC_DIR = setup_vlc_path()
vlc = None
VLC_ERROR = ""
try:
    import vlc  # noqa: E402
except Exception as exc:  # libvlc missing or wrong bitness
    VLC_ERROR = str(exc)


try:
    import overlay
except Exception:  # keep the player working even if the overlay part fails to load
    overlay = None
    VLC_ERROR += " | overlay: " + traceback.format_exc()[-300:]


def set_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def get_monitors():
    """Return a list of (x, y, width, height) for every connected screen."""
    from ctypes import wintypes

    found = []
    try:
        proc_type = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.POINTER(wintypes.RECT), ctypes.c_ssize_t,
        )

        def callback(hmon, hdc, rect, lparam):
            r = rect.contents
            found.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
            return 1

        ctypes.windll.user32.EnumDisplayMonitors(None, None, proc_type(callback), 0)
    except Exception:
        pass
    return found


def fmt_time(ms):
    if ms is None or ms < 0:
        ms = 0
    s = int(ms // 1000)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return "%d:%02d:%02d" % (h, m, sec) if h else "%02d:%02d" % (m, sec)


class PlayerApp:
    def __init__(self, root):
        self.root = root
        self.config = load_config()
        self.folder = None
        self.files = []
        self.monitors = []
        self.preview_path = None
        self.live_path = None
        self.live_active = False
        self.words = None
        self.live_started = 0.0
        self.drag_prev = False
        self.drag_live = False

        self.instance = vlc.Instance("--no-video-title-show", "--quiet", "--no-snapshot-preview")
        self.prev = self.instance.media_player_new()
        self.live = self.instance.media_player_new()

        self.loop = tk.BooleanVar(value=False)
        self.volume = tk.IntVar(value=100)

        root.title(APP_NAME)
        root.geometry("1000x680")
        root.minsize(900, 620)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.build_ui()
        self.build_live_window()
        self.refresh_monitors()

        root.update()
        self.prev.set_hwnd(self.prev_frame.winfo_id())

        if overlay is not None:
            self.words = overlay.WordsOverlay(root)
        root.bind("<F5>", lambda e: self.send_live())
        root.bind("<F6>", lambda e: self.send_live(with_words=True))
        root.bind("<Escape>", lambda e: self.stop_live())

        last = self.config.get("folder")
        if last and os.path.isdir(last):
            self.load_folder(last)

        self.tick()

    # ------------------------------------------------------------ interface
    def build_ui(self):
        root = self.root
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)

        left = ttk.Frame(root, padding=10)
        left.grid(row=0, column=0, sticky="ns")
        left.rowconfigure(2, weight=1)

        ttk.Button(left, text="Open video folder...", command=self.choose_folder).grid(
            row=0, column=0, sticky="ew", pady=(0, 4))
        self.folder_label = ttk.Label(left, text="No folder chosen", width=34, wraplength=260)
        self.folder_label.grid(row=1, column=0, sticky="w", pady=(0, 6))

        list_frame = ttk.Frame(left)
        list_frame.grid(row=2, column=0, sticky="nsew")
        list_frame.rowconfigure(0, weight=1)
        self.listbox = tk.Listbox(list_frame, width=38, exportselection=False,
                                  activestyle="none", font=("Segoe UI", 10))
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        self.listbox.bind("<<ListboxSelect>>", self.on_select)

        ttk.Button(left, text="Reload list", command=self.reload_folder).grid(
            row=3, column=0, sticky="ew", pady=(6, 0))

        right = ttk.Frame(root, padding=(0, 10, 10, 10))
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)

        ttk.Label(right, text="PREVIEW (muted, laptop only)", font=("Segoe UI", 10, "bold")).grid(
            row=0, column=0, sticky="w")
        self.prev_frame = tk.Frame(right, bg="black", width=560, height=315)
        self.prev_frame.grid(row=1, column=0, sticky="n", pady=(2, 4))
        self.prev_frame.grid_propagate(False)

        prow = ttk.Frame(right)
        prow.grid(row=2, column=0, sticky="ew")
        prow.columnconfigure(1, weight=1)
        self.prev_btn = ttk.Button(prow, text="Pause", width=8, command=self.prev_toggle)
        self.prev_btn.grid(row=0, column=0, padx=(0, 6))
        self.prev_seek = ttk.Scale(prow, from_=0, to=1000, orient="horizontal")
        self.prev_seek.grid(row=0, column=1, sticky="ew")
        self.prev_seek.bind("<ButtonPress-1>", lambda e: setattr(self, "drag_prev", True))
        self.prev_seek.bind("<ButtonRelease-1>", lambda e: self.seek_release(self.prev, self.prev_seek, "drag_prev"))
        self.prev_time = ttk.Label(prow, text="00:00 / 00:00", width=14)
        self.prev_time.grid(row=0, column=2, padx=(6, 0))

        ttk.Separator(right).grid(row=3, column=0, sticky="ew", pady=10)

        ttk.Label(right, text="PROJECTOR", font=("Segoe UI", 10, "bold")).grid(row=4, column=0, sticky="w")
        srow = ttk.Frame(right)
        srow.grid(row=5, column=0, sticky="ew", pady=(2, 6))
        ttk.Label(srow, text="Show live on:").grid(row=0, column=0, padx=(0, 6))
        self.screen_box = ttk.Combobox(srow, state="readonly", width=34)
        self.screen_box.grid(row=0, column=1, padx=(0, 6))
        ttk.Button(srow, text="Refresh screens", command=self.refresh_monitors).grid(row=0, column=2)

        self.status = tk.Label(right, text="Nothing live. Projector shows EasyWorship.",
                               font=("Segoe UI", 11, "bold"), fg="#444444", anchor="w")
        self.status.grid(row=6, column=0, sticky="ew", pady=(0, 6))

        brow = ttk.Frame(right)
        brow.grid(row=7, column=0, sticky="ew")
        brow.columnconfigure(0, weight=1)
        brow.columnconfigure(1, weight=1)
        self.send_btn = tk.Button(brow, text="SEND LIVE  (F5)", bg="#1e8e3e", fg="white",
                                  activebackground="#17702f", activeforeground="white",
                                  font=("Segoe UI", 13, "bold"), height=2, command=self.send_live)
        self.send_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.stop_btn = tk.Button(brow, text="STOP LIVE  (Esc)", bg="#c5221f", fg="white",
                                  activebackground="#9c1b19", activeforeground="white",
                                  font=("Segoe UI", 13, "bold"), height=2, command=self.stop_live)
        self.stop_btn.grid(row=0, column=1, sticky="ew")
        self.words_btn = tk.Button(brow, text="SEND LIVE + SCRIPTURE  (F6)\nvideo behind EasyWorship words",
                                   bg="#1a56b0", fg="white", activebackground="#134384",
                                   activeforeground="white", font=("Segoe UI", 11, "bold"), height=2,
                                   command=lambda: self.send_live(with_words=True))
        self.words_btn.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        if overlay is None:
            self.words_btn.configure(state="disabled")

        lrow = ttk.Frame(right)
        lrow.grid(row=8, column=0, sticky="ew", pady=(8, 0))
        lrow.columnconfigure(4, weight=1)
        self.live_btn = ttk.Button(lrow, text="Pause live", width=11, command=self.live_toggle)
        self.live_btn.grid(row=0, column=0, padx=(0, 10))
        ttk.Checkbutton(lrow, text="Loop", variable=self.loop, command=self.on_loop_toggle).grid(
            row=0, column=1, padx=(0, 10))
        ttk.Label(lrow, text="Volume").grid(row=0, column=2)
        self.vol_scale = ttk.Scale(lrow, from_=0, to=100, orient="horizontal", length=140,
                                   command=self.on_volume)
        self.vol_scale.set(100)
        self.vol_scale.grid(row=0, column=3, padx=(6, 0))

        lseek = ttk.Frame(right)
        lseek.grid(row=9, column=0, sticky="ew", pady=(6, 0))
        lseek.columnconfigure(0, weight=1)
        self.live_seek = ttk.Scale(lseek, from_=0, to=1000, orient="horizontal")
        self.live_seek.grid(row=0, column=0, sticky="ew")
        self.live_seek.bind("<ButtonPress-1>", lambda e: setattr(self, "drag_live", True))
        self.live_seek.bind("<ButtonRelease-1>", lambda e: self.seek_release(self.live, self.live_seek, "drag_live"))
        self.live_time = ttk.Label(lseek, text="00:00 / 00:00", width=14)
        self.live_time.grid(row=0, column=1, padx=(6, 0))

    def build_live_window(self):
        self.live_win = tk.Toplevel(self.root)
        self.live_win.withdraw()
        self.live_win.configure(bg="black")
        self.live_win.overrideredirect(True)
        self.live_frame = tk.Frame(self.live_win, bg="black")
        self.live_frame.pack(fill="both", expand=True)
        self.live_win.protocol("WM_DELETE_WINDOW", self.stop_live)

    # -------------------------------------------------------------- screens
    def refresh_monitors(self):
        previous = self.screen_box.current()
        self.monitors = get_monitors()
        if not self.monitors:
            self.monitors = [(0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())]
        labels = []
        default = 0
        for i, (x, y, w, h) in enumerate(self.monitors):
            is_main = (x == 0 and y == 0)
            labels.append("Screen %d: %dx%d %s" % (i + 1, w, h, "(laptop)" if is_main else "(extended)"))
            if not is_main and default == 0:
                default = i
        self.screen_box["values"] = labels
        if 0 <= previous < len(labels) and len(labels) > 1 and previous != 0:
            self.screen_box.current(previous)
        else:
            self.screen_box.current(default)
        if len(self.monitors) == 1:
            self.set_status("Only one screen found. Connect the projector, set Windows to Extend, then press Refresh screens.", "#b06000")

    def target_monitor(self):
        idx = self.screen_box.current()
        if idx < 0 or idx >= len(self.monitors):
            idx = 0
        return self.monitors[idx]

    # --------------------------------------------------------------- videos
    def choose_folder(self):
        start = self.folder or self.config.get("folder") or os.path.expanduser("~")
        folder = filedialog.askdirectory(title="Choose the folder with your videos", initialdir=start)
        if folder:
            self.load_folder(folder)

    def reload_folder(self):
        if self.folder:
            self.load_folder(self.folder)

    def load_folder(self, folder):
        self.folder = folder
        self.config["folder"] = folder
        save_config(self.config)
        try:
            names = [n for n in os.listdir(folder) if n.lower().endswith(VIDEO_EXTS)]
        except OSError as exc:
            messagebox.showerror(APP_NAME, "Could not read that folder:\n%s" % exc)
            return
        names.sort(key=str.lower)
        self.files = [os.path.join(folder, n) for n in names]
        self.listbox.delete(0, "end")
        for n in names:
            self.listbox.insert("end", n)
        short = folder if len(folder) < 40 else "..." + folder[-37:]
        self.folder_label.configure(text="%s\n%d video(s)" % (short, len(names)))

    def on_select(self, _event=None):
        sel = self.listbox.curselection()
        if not sel:
            return
        path = self.files[sel[0]]
        self.preview_path = path
        self.load_media(self.prev, path, no_audio=True)

    def load_media(self, player, path, no_audio=False, start_ms=0):
        media = self.instance.media_new(path)
        if no_audio:
            media.add_option(":no-audio")
        if self.loop.get():
            media.add_option(":input-repeat=65535")
        if start_ms > 0:
            media.add_option(":start-time=%.2f" % (start_ms / 1000.0))
        player.set_media(media)
        player.play()

    # ------------------------------------------------------------- preview
    def prev_toggle(self):
        if not self.preview_path:
            return
        state = self.prev.get_state()
        if state in (vlc.State.Ended, vlc.State.Stopped, vlc.State.NothingSpecial, vlc.State.Error):
            self.load_media(self.prev, self.preview_path, no_audio=True)
        else:
            self.prev.pause()

    # ---------------------------------------------------------------- live
    def send_live(self, with_words=False):
        if not self.preview_path:
            messagebox.showinfo(APP_NAME, "Pick a video from the list first.")
            return
        x, y, w, h = self.target_monitor()
        if x == 0 and y == 0 and len(self.monitors) > 1:
            if not messagebox.askyesno(APP_NAME, "You chose the laptop screen. This will cover your laptop. Continue?"):
                return
        elif len(self.monitors) == 1:
            if not messagebox.askyesno(APP_NAME, "No projector screen found, so this will cover your laptop screen. Continue?"):
                return

        self.live.stop()
        self.live_win.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.live_win.deiconify()
        self.live_win.attributes("-topmost", True)
        self.live_win.update_idletasks()
        self.live_win.lift()
        self.live.set_hwnd(self.live_frame.winfo_id())

        self.live_path = self.preview_path
        self.load_media(self.live, self.live_path)
        self.live_active = True
        self.live_started = time.time()
        self.root.after(400, self.apply_volume)
        self.root.after(1200, self.apply_volume)
        self.root.after(200, self.root.focus_force)
        self.set_status("LIVE: " + os.path.basename(self.live_path), "#c5221f")
        if with_words and self.words is not None:
            self.root.after(500, self.start_words)

    def start_words(self):
        if not self.live_active:
            return
        try:
            hwnd = overlay.GetAncestor(self.live_win.winfo_id(), 2)
            ok = self.words.start(self.target_monitor(), hwnd)
        except Exception:
            log_error(traceback.format_exc())
            ok = False
        name = os.path.basename(self.live_path)
        if ok:
            self.set_status("LIVE + SCRIPTURE: " + name, "#c5221f")
        else:
            self.set_status("LIVE (video only): " + name + "  -  EasyWorship window not found. "
                            "Show a scripture in EasyWorship, then press F6 again.", "#b06000")

    def stop_live(self):
        if self.words is not None:
            self.words.stop()
        try:
            self.live.stop()
        except Exception:
            pass
        self.live_active = False
        self.live_win.withdraw()
        self.set_status("Nothing live. Projector shows EasyWorship.", "#444444")
        self.live_seek.set(0)
        self.live_time.configure(text="00:00 / 00:00")

    def live_toggle(self):
        if self.live_active:
            self.live.pause()

    def on_loop_toggle(self):
        # Reload both players so the loop setting applies right now,
        # carrying on from the current position.
        if self.live_active and self.live_path:
            pos = max(self.live.get_time(), 0)
            self.load_media(self.live, self.live_path, start_ms=pos)
            self.live_started = time.time()
            self.root.after(400, self.apply_volume)
        if self.preview_path and self.prev.get_media() is not None:
            pos = max(self.prev.get_time(), 0)
            self.load_media(self.prev, self.preview_path, no_audio=True, start_ms=pos)

    def on_volume(self, _value=None):
        self.apply_volume()

    def apply_volume(self):
        try:
            self.live.audio_set_volume(int(float(self.vol_scale.get())))
        except Exception:
            pass

    def seek_release(self, player, scale, drag_attr):
        setattr(self, drag_attr, False)
        try:
            if player.get_length() > 0:
                player.set_position(float(scale.get()) / 1000.0)
        except Exception:
            pass

    def set_status(self, text, color):
        self.status.configure(text=text, fg=color)

    # ---------------------------------------------------------------- tick
    def tick(self):
        try:
            self.update_ui()
        except Exception:
            log_error(traceback.format_exc())
        self.root.after(250, self.tick)

    def update_ui(self):
        # preview
        if self.preview_path:
            length = self.prev.get_length()
            cur = self.prev.get_time()
            if length > 0 and not self.drag_prev:
                self.prev_seek.set(min(1000.0, max(0.0, cur * 1000.0 / length)))
            self.prev_time.configure(text="%s / %s" % (fmt_time(cur), fmt_time(length)))
            self.prev_btn.configure(text="Pause" if self.prev.is_playing() else "Play")

        # live
        if self.live_active:
            state = self.live.get_state()
            settled = (time.time() - self.live_started) > 1.5
            if settled and state == vlc.State.Ended:
                if self.loop.get():
                    self.load_media(self.live, self.live_path)
                    self.live_started = time.time()
                    self.root.after(400, self.apply_volume)
                else:
                    self.stop_live()
                    return
            elif settled and state == vlc.State.Error:
                self.stop_live()
                messagebox.showerror(APP_NAME, "This video could not be played.")
                return
            length = self.live.get_length()
            cur = self.live.get_time()
            if length > 0 and not self.drag_live:
                self.live_seek.set(min(1000.0, max(0.0, cur * 1000.0 / length)))
            self.live_time.configure(text="%s / %s" % (fmt_time(cur), fmt_time(length)))
            self.live_btn.configure(text="Pause live" if self.live.is_playing() else "Resume live")
        else:
            self.live_btn.configure(text="Pause live")

    # --------------------------------------------------------------- close
    def on_close(self):
        if self.words is not None:
            self.words.stop()
        if self.live_active:
            if not messagebox.askyesno(APP_NAME, "A video is live. Stop it and close the app?"):
                return
        try:
            self.live.stop()
            self.prev.stop()
            self.live.release()
            self.prev.release()
            self.instance.release()
        except Exception:
            pass
        self.root.destroy()


def selftest():
    """Used by the build: checks that the bundled VLC engine really loads."""
    out = os.path.join(base_dir(), "selftest.txt")
    try:
        if vlc is None:
            raise RuntimeError("VLC engine not found: " + VLC_ERROR)
        inst = vlc.Instance("--quiet")
        if inst is None:
            raise RuntimeError("VLC engine started but could not create an instance")
        player = inst.media_player_new()
        version = vlc.libvlc_get_version()
        if isinstance(version, bytes):
            version = version.decode("utf-8", "replace")
        lines = ["engine=%s dir=%s player=%s" % (version, VLC_DIR, bool(player))]
        ok = True
        data = os.environ.get("PLAYER_TESTDATA")
        if data:
            if overlay is None:
                raise RuntimeError("overlay part did not load: " + VLC_ERROR)
            ok = overlay.overlay_selftest(vlc, data, lines)
        with open(out, "w", encoding="utf-8") as f:
            f.write(("OK\n" if ok else "FAIL\n") + "\n".join(lines) + "\n")
        return 0 if ok else 1
    except Exception:
        with open(out, "w", encoding="utf-8") as f:
            f.write("FAIL\n" + traceback.format_exc())
        return 1


def main():
    set_dpi_aware()
    if "--fake" in sys.argv:
        overlay.fake_easyworship()
        return
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    root = tk.Tk()
    if vlc is None:
        messagebox.showerror(
            APP_NAME,
            "The video engine (VLC) was not found.\n\n"
            "Make sure the 'vlc' folder is next to ProjectorPlayer.exe, "
            "or install 64-bit VLC.\n\n" + VLC_ERROR,
        )
        return
    try:
        PlayerApp(root)
        root.mainloop()
    except Exception:
        log_error(traceback.format_exc())
        messagebox.showerror(APP_NAME, "Something went wrong:\n\n" + traceback.format_exc()[-800:])


if __name__ == "__main__":
    main()
