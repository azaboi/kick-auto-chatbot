import os
import sys
import glob
import json
import re
import random
import time
import threading
import tempfile
import shutil
import subprocess
import requests
import websocket
import urllib.request
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
import logging

# Logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

COOKIE_FOLDER = "cookies"
PROFILES_DIR = "chrome_profiles"
CHATS_FILE = "chats.txt"
ID_FILE = "id.txt"
EMOTES_FILE = "emotes.txt"
BASE_DEBUG_PORT = 9300

def find_chrome_executable():
    """Tizimdan chrome.exe faylining to'liq yo'lini aniqlaydi."""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe")
        path, _ = winreg.QueryValueEx(key, None)
        if path and os.path.exists(path):
            return path
    except Exception:
        pass

    paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe"),
    ]
    for p in paths:
        if os.path.exists(p):
            return p

    return "chrome.exe"

def fix_profile_window_placement(profile_dir):
    """Eski chetga surilgan koordinatalarni tozalab, markazda ochilishini ta'minlaydi."""
    try:
        pref_path = os.path.join(profile_dir, "Default", "Preferences")
        if os.path.exists(pref_path):
            with open(pref_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if "browser" in data and "window_placement" in data["browser"]:
                del data["browser"]["window_placement"]
                with open(pref_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2)
    except Exception:
        pass

def set_chrome_window_geometry(pid, x, y, width, height):
    """Win32 API orqali Chrome oynasining o'lchami va joylashuvini kafolatli o'rnatadi."""
    try:
        import ctypes
        import ctypes.wintypes
        user32 = ctypes.windll.user32
        
        hwnds = []
        def enum_windows_proc(hwnd, lParam):
            if user32.IsWindowVisible(hwnd):
                win_pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
                if win_pid.value == pid:
                    hwnds.append(hwnd)
            return True

        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)
        user32.EnumWindows(EnumWindowsProc(enum_windows_proc), 0)

        for hwnd in hwnds:
            # 0x0044 = SWP_NOZORDER (0x0004) | SWP_SHOWWINDOW (0x0040)
            user32.SetWindowPos(hwnd, 0, int(x), int(y), int(width), int(height), 0x0044)
    except Exception:
        pass

def clean_channel_slug(raw_name):
    """Kanal nomini yoki URL manzilini toza slug ko'rinishiga keltiradi."""
    if not raw_name:
        return ""
    slug = str(raw_name).strip()
    slug = re.sub(r"^https?://", "", slug, flags=re.IGNORECASE)
    slug = re.sub(r"^www\.", "", slug, flags=re.IGNORECASE)
    slug = re.sub(r"^kick\.com/", "", slug, flags=re.IGNORECASE)
    slug = slug.split("?")[0].split("#")[0].strip("/")
    return slug

def fetch_kick_channel_emotes(channel_slug):
    """Kick API orqali kanalning maxsus va global live animatsion emotelarini oladi."""
    emotes = []
    slug = clean_channel_slug(channel_slug)
    if not slug:
        return emotes
    try:
        url = f"https://kick.com/emotes/{slug}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4) as r:
            data = json.loads(r.read())
            for group in data:
                for e in group.get("emotes", []):
                    eid = e.get("id")
                    ename = e.get("name")
                    if eid and ename:
                        emotes.append(f"[emote:{eid}:{ename}]")
    except Exception:
        pass
    return emotes

def clean_cookie(cookie):
    """Cookie formatini Kick bilan moslashtiradi."""
    c = cookie.copy()
    if "sameSite" in c and c["sameSite"]:
        same_site_str = str(c["sameSite"]).lower()
        if same_site_str in ["lax", "strict", "none"]:
            c["sameSite"] = same_site_str.capitalize()
        else:
            c["sameSite"] = "None"
    c.pop("storeId", None)
    if "expirationDate" in c:
        try:
            c["expiry"] = int(c["expirationDate"])
            del c["expirationDate"]
        except (ValueError, TypeError):
            pass
    if "expiry" in c:
        try:
            c["expiry"] = int(c["expiry"])
        except (ValueError, TypeError):
            pass
    return c

class ChatBotGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Kick.com Multi-Account Ultra-Fast Parallel Chat Bot")
        self.root.geometry("980x800")
        self.root.minsize(860, 680)
        
        # Oyna uslubi (theme)
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        # Variables
        self.running_sessions = {}
        self.stop_events = {}
        self.session_threads = {}
        self.chrome_processes = {}
        self.ws_connections = {}
        self.active_cookie_files = set()
        self._syncing_range = False
        
        self.global_stop_event = threading.Event()
        self.rotation_stop_event = threading.Event()
        self.rotation_thread = None
        self.session_lock = threading.Lock()
        
        self.chats_messages = []
        self.id_messages = []
        self.emotes_messages = []
        self.messages = []
        self.cookie_files = []
        self.chrome_exe = find_chrome_executable()
        
        # Load resources
        self.load_messages()
        self.load_cookie_files()
        
        self.setup_gui()
        
    def setup_gui(self):
        # Asosiy ramka
        main_frame = ttk.Frame(self.root, padding="15")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # Sarlavha va qisqa statistika
        title_frame = ttk.Frame(main_frame)
        title_frame.grid(row=0, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=(0, 10))
        
        title_label = ttk.Label(title_frame, text="⚡ KICK.COM ULTRA-FAST CHAT BOT PRO", font=("Segoe UI", 16, "bold"), foreground="#007acc")
        title_label.pack(side=tk.LEFT)

        info_badges = ttk.Frame(title_frame)
        info_badges.pack(side=tk.RIGHT)

        self.acc_count_label = ttk.Label(info_badges, text=f"👥 Akkauntlar: {len(self.cookie_files)} ta", font=("Segoe UI", 10, "bold"), foreground="#28a745")
        self.acc_count_label.pack(side=tk.LEFT, padx=(0, 18))

        self.msg_count_label = ttk.Label(info_badges, text=f"💬 Xabarlar (chats.txt): {len(self.messages)} ta", font=("Segoe UI", 10, "bold"), foreground="#17a2b8")
        self.msg_count_label.pack(side=tk.LEFT)

        total_accounts = max(1, len(self.cookie_files))
        default_sessions = min(5, len(self.cookie_files)) if self.cookie_files else 5

        # 1. Sozlamalar paneli (2 ta chiroyli tabga bo'lingan)
        self.control_notebook = ttk.Notebook(main_frame)
        self.control_notebook.grid(row=1, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=(0, 8))

        basic_tab = ttk.Frame(self.control_notebook, padding="12")
        advanced_tab = ttk.Frame(self.control_notebook, padding="12")
        self.control_notebook.add(basic_tab, text="  ⚡ Asosiy Boshqaruv  ")
        self.control_notebook.add(advanced_tab, text="  🔄 Oraliq & Avto-Almashish  ")

        # --- TAB 1: ASOSIY BOSHQARUV ---
        ttk.Label(basic_tab, text="Target Channel (Streamer nomi):", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky=tk.W, pady=5)
        self.channel_var = tk.StringVar(value="")
        channel_entry = ttk.Entry(basic_tab, textvariable=self.channel_var, width=28, font=("Segoe UI", 10))
        channel_entry.grid(row=0, column=1, sticky=tk.W, padx=(10, 24), pady=5)
        channel_entry.bind("<Return>", lambda event: self.start_sessions())
        channel_entry.focus()

        ttk.Label(basic_tab, text="Parallel Brauzerlar Soni:", font=("Segoe UI", 10, "bold")).grid(row=0, column=2, sticky=tk.W, pady=5)
        self.sessions_var = tk.IntVar(value=default_sessions)
        self.sessions_spinbox = ttk.Spinbox(basic_tab, from_=1, to=total_accounts, 
                                            textvariable=self.sessions_var, width=8, font=("Segoe UI", 10, "bold"))
        self.sessions_spinbox.grid(row=0, column=3, sticky=tk.W, padx=(8, 0), pady=5)

        ttk.Label(basic_tab, text="Ochilishi orasidagi kechikish (Delay):", font=("Segoe UI", 10)).grid(row=1, column=0, sticky=tk.W, pady=5)
        self.startup_delay_var = tk.IntVar(value=0)
        ttk.Spinbox(basic_tab, from_=0, to=60, textvariable=self.startup_delay_var, width=8, font=("Segoe UI", 10)).grid(row=1, column=1, sticky=tk.W, padx=(10, 24), pady=5)

        ttk.Label(basic_tab, text="Xabar Interval (Sekund):", font=("Segoe UI", 10, "bold")).grid(row=1, column=2, sticky=tk.W, pady=5)
        interval_frame = ttk.Frame(basic_tab)
        interval_frame.grid(row=1, column=3, sticky=tk.W, padx=(8, 0), pady=5)
        
        self.min_interval_var = tk.IntVar(value=1)
        self.max_interval_var = tk.IntVar(value=2)
        
        ttk.Label(interval_frame, text="Min:").grid(row=0, column=0)
        ttk.Spinbox(interval_frame, from_=1, to=300, textvariable=self.min_interval_var, width=5, font=("Segoe UI", 9)).grid(row=0, column=1, padx=(3, 8))
        ttk.Label(interval_frame, text="Max:").grid(row=0, column=2)
        ttk.Spinbox(interval_frame, from_=1, to=300, textvariable=self.max_interval_var, width=5, font=("Segoe UI", 9)).grid(row=0, column=3, padx=(3, 0))

        # Xabarlar Manbasi
        source_frame = ttk.Frame(basic_tab)
        source_frame.grid(row=2, column=0, columnspan=4, sticky=(tk.W, tk.E), pady=(8, 0))
        
        ttk.Label(source_frame, text="Xabarlar Manbasi:", font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=(0, 15))
        self.msg_source_var = tk.StringVar(value="chats")
        
        ttk.Radiobutton(source_frame, text="📄 chats.txt (Odatiy)", variable=self.msg_source_var, 
                        value="chats", command=self.on_msg_source_changed).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Radiobutton(source_frame, text="📑 id.txt (Maxsus / Ruscha)", variable=self.msg_source_var, 
                        value="id", command=self.on_msg_source_changed).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Radiobutton(source_frame, text="🎭 Live Emotes (Animatsion)", variable=self.msg_source_var, 
                        value="emotes", command=self.on_msg_source_changed).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Radiobutton(source_frame, text="👁️ Faqat Tomosha (Viewer)", variable=self.msg_source_var, 
                        value="viewer", command=self.on_msg_source_changed).pack(side=tk.LEFT)

        # Rejim va Oyna O'lchami
        options_frame = ttk.Frame(basic_tab)
        options_frame.grid(row=3, column=0, columnspan=4, sticky=(tk.W, tk.E), pady=(8, 0))
        
        ttk.Label(options_frame, text="Rejim:", font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=(0, 8))
        self.mode_var = tk.StringVar(value="parallel")
        ttk.Radiobutton(options_frame, text="⚡ Parallel", variable=self.mode_var, value="parallel").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Radiobutton(options_frame, text="Ketma-ket", variable=self.mode_var, value="sequential").pack(side=tk.LEFT, padx=(0, 18))

        ttk.Label(options_frame, text="Oyna:", font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=(0, 8))
        self.window_size_var = tk.StringVar(value="grid_6x2")
        ttk.Radiobutton(options_frame, text="🔲 6x2 Grid (12 ta)", variable=self.window_size_var, value="grid_6x2", command=self.on_window_size_changed).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Radiobutton(options_frame, text="📱 iPhone 15", variable=self.window_size_var, value="iphone15", command=self.on_window_size_changed).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Radiobutton(options_frame, text="💻 Desktop", variable=self.window_size_var, value="desktop", command=self.on_window_size_changed).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Radiobutton(options_frame, text="🖥️ O'rtacha", variable=self.window_size_var, value="medium", command=self.on_window_size_changed).pack(side=tk.LEFT)

        # --- TAB 2: ORALIQ & AVTO-ALMASHISH ---
        range_section = ttk.LabelFrame(advanced_tab, text="  Aniq Akkaunt Oralig'i (Dan - Gacha)  ", padding="10")
        range_section.pack(fill=tk.X, pady=(0, 10))

        self.range_start_var = tk.IntVar(value=1)
        self.range_end_var = tk.IntVar(value=min(default_sessions, total_accounts))

        ttk.Label(range_section, text="Dan:", font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=(0, 5))
        self.range_start_spinbox = ttk.Spinbox(range_section, from_=1, to=total_accounts, textvariable=self.range_start_var, width=6, font=("Segoe UI", 10, "bold"))
        self.range_start_spinbox.pack(side=tk.LEFT, padx=(0, 15))

        ttk.Label(range_section, text="Gacha:", font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=(0, 5))
        self.range_end_spinbox = ttk.Spinbox(range_section, from_=1, to=total_accounts, textvariable=self.range_end_var, width=6, font=("Segoe UI", 10, "bold"))
        self.range_end_spinbox.pack(side=tk.LEFT, padx=(0, 20))

        self.range_preview_label = ttk.Label(range_section, text="", font=("Segoe UI", 10, "bold"), foreground="#007acc")
        self.range_preview_label.pack(side=tk.LEFT)

        rotate_section = ttk.LabelFrame(advanced_tab, text="  Avtomatik Sessiya Almashish (Auto-Rotation)  ", padding="10")
        rotate_section.pack(fill=tk.X)

        rotate_row1 = ttk.Frame(rotate_section)
        rotate_row1.pack(fill=tk.X, pady=(0, 6))

        self.auto_rotate_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(rotate_row1, text="🔄 Avto-almashishni yoqish (Vaqt tugagach keyingi guruhga o'tish)", variable=self.auto_rotate_var).pack(side=tk.LEFT, padx=(0, 20))

        self.rotate_loop_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(rotate_row1, text="🔁 Oxirida 1-dan qayta boshlash (Loop)", variable=self.rotate_loop_var).pack(side=tk.LEFT)

        rotate_row2 = ttk.Frame(rotate_section)
        rotate_row2.pack(fill=tk.X)

        ttk.Label(rotate_row2, text="Har bir sessiya vaqti (daqiqa):", font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=(0, 6))
        self.rotate_minutes_var = tk.IntVar(value=60)
        ttk.Spinbox(rotate_row2, from_=1, to=1440, textvariable=self.rotate_minutes_var, width=6, font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=(0, 20))

        ttk.Label(rotate_row2, text="Har guruhda nechta brauzer:", font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=(0, 6))
        self.rotate_batch_var = tk.IntVar(value=min(10, total_accounts))
        self.rotate_batch_spinbox = ttk.Spinbox(rotate_row2, from_=1, to=total_accounts, textvariable=self.rotate_batch_var, width=6, font=("Segoe UI", 10, "bold"))
        self.rotate_batch_spinbox.pack(side=tk.LEFT, padx=(0, 20))

        self.rotate_status_label = ttk.Label(rotate_row2, text="Holat: O'chiq", font=("Segoe UI", 9, "bold"), foreground="#6c757d")
        self.rotate_status_label.pack(side=tk.LEFT)

        self.sessions_var.trace_add("write", self.on_sessions_count_changed)
        self.range_start_var.trace_add("write", lambda *args: self.on_range_changed("start"))
        self.range_end_var.trace_add("write", lambda *args: self.on_range_changed("end"))
        self.update_range_preview()
        
        # Boshqaruv tugmalari (Har ikkala tab uchun umumiy)
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=2, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=(2, 10))
        
        self.start_button = tk.Button(button_frame, text="▶ Start / Yangilash", command=self.start_sessions, 
                                      bg="#007acc", fg="white", font=("Segoe UI", 10, "bold"), padx=14, pady=4, relief="flat", cursor="hand2")
        self.start_button.pack(side=tk.LEFT, padx=(0, 10))

        # Maxsus 1-kliklik Faqat Tomosha (Viewer) tugmasi
        self.viewer_button = tk.Button(button_frame, text="👁️ Faqat Tomosha (Viewer)", command=self.start_viewer_mode, 
                                       bg="#6f42c1", fg="white", font=("Segoe UI", 10, "bold"), padx=12, pady=4, relief="flat", cursor="hand2")
        self.viewer_button.pack(side=tk.LEFT, padx=(0, 10))

        self.start_all_button = tk.Button(button_frame, text="⚡ START ALL (Barchasi bir vaqtda!)", command=self.start_all_sessions_now, 
                                          bg="#28a745", fg="white", font=("Segoe UI", 10, "bold"), padx=14, pady=4, relief="flat", cursor="hand2")
        self.start_all_button.pack(side=tk.LEFT, padx=(0, 10))
        
        self.stop_button = tk.Button(button_frame, text="⏹ Stop All (To'xtatish)", command=self.stop_all_sessions, state="disabled",
                                     bg="#dc3545", fg="white", font=("Segoe UI", 10, "bold"), padx=12, pady=4, relief="flat", cursor="hand2")
        self.stop_button.pack(side=tk.LEFT, padx=(0, 10))
        
        refresh_button = tk.Button(button_frame, text="🔄 Refresh Files", command=self.refresh_files,
                                   bg="#6c757d", fg="white", font=("Segoe UI", 10), padx=10, pady=4, relief="flat", cursor="hand2")
        refresh_button.pack(side=tk.LEFT)
        
        # Status frame (Log maydoni)
        status_frame = ttk.LabelFrame(main_frame, text="  Jurnal va Holat (Status Log)  ", padding="10")
        status_frame.grid(row=3, column=0, columnspan=3, sticky=(tk.W, tk.E, tk.N, tk.S), pady=(0, 10))
        
        self.status_text = scrolledtext.ScrolledText(status_frame, height=18, width=95, font=("Consolas", 10), bg="#1e1e1e", fg="#d4d4d4", insertbackground="white")
        self.status_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # Active sessions display
        sessions_frame = ttk.LabelFrame(main_frame, text="  Faol Sessiyalar (Active Sessions)  ", padding="8")
        sessions_frame.grid(row=4, column=0, columnspan=3, sticky=(tk.W, tk.E))
        
        self.sessions_label = ttk.Label(sessions_frame, text="Hozirda faol sessiyalar yo'q", font=("Segoe UI", 10, "bold"), foreground="#6c757d")
        self.sessions_label.grid(row=0, column=0, sticky=tk.W)
        
        # Grid konfiguratsiyasi
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(0, weight=1)
        main_frame.rowconfigure(3, weight=1)
        status_frame.columnconfigure(0, weight=1)
        status_frame.rowconfigure(0, weight=1)
        
    def refresh_files(self):
        """Fayllarni qayta yuklash."""
        self.load_messages()
        self.load_cookie_files()
        self.acc_count_label.config(text=f"👥 Akkauntlar: {len(self.cookie_files)} ta")
        self.update_active_messages()
        total_accounts = max(1, len(self.cookie_files))
        self.sessions_spinbox.config(to=total_accounts)
        self.range_start_spinbox.config(to=total_accounts)
        self.range_end_spinbox.config(to=total_accounts)
        self.rotate_batch_spinbox.config(to=total_accounts)
        self.update_range_preview()
        self.log(f"Fayllar yangilandi: {len(self.cookie_files)} ta akkaunt, chats.txt ({len(self.chats_messages)}), id.txt ({len(self.id_messages)}), emotes.txt ({len(self.emotes_messages)}).")
        messagebox.showinfo("Yangilandi", f"{len(self.cookie_files)} ta akkaunt va barcha xabarlar yangilandi!")

    def on_sessions_count_changed(self, *args):
        """Parallel brauzerlar soni o'zgarganda Gacha qiymatini moslashtiradi."""
        if self._syncing_range:
            return
        try:
            count = self.sessions_var.get()
            start = self.range_start_var.get()
        except (tk.TclError, ValueError):
            return
        total = max(1, len(self.cookie_files))
        start = max(1, min(start, total))
        count = max(1, min(count, total))
        end = min(total, start + count - 1)
        self._syncing_range = True
        self.range_end_var.set(end)
        self._syncing_range = False
        self.update_range_preview()

    def on_range_changed(self, which):
        """Dan yoki Gacha qiymati o'zgarganda brauzerlar sonini va oraliqni sinxronlaydi."""
        if self._syncing_range:
            return
        try:
            start = self.range_start_var.get()
            end = self.range_end_var.get()
        except (tk.TclError, ValueError):
            return
        total = max(1, len(self.cookie_files))
        start = max(1, min(start, total))
        end = max(1, min(end, total))
        self._syncing_range = True
        if which == "start" and start > end:
            end = start
            self.range_end_var.set(end)
        elif which == "end" and end < start:
            start = end
            self.range_start_var.set(start)
        self.sessions_var.set(end - start + 1)
        self._syncing_range = False
        self.update_range_preview()

    def update_range_preview(self):
        """Tanlangan akkauntlar oralig'ini GUI da ko'rsatadi."""
        if not self.cookie_files:
            self.range_preview_label.config(text="Akkauntlar topilmadi")
            return
        try:
            start = max(1, min(self.range_start_var.get(), len(self.cookie_files)))
            end = max(start, min(self.range_end_var.get(), len(self.cookie_files)))
        except (tk.TclError, ValueError):
            return
        first_acc = os.path.basename(self.cookie_files[start - 1]).replace(".json", "")
        last_acc = os.path.basename(self.cookie_files[end - 1]).replace(".json", "")
        count = end - start + 1
        self.range_preview_label.config(text=f"Tanlangan: {first_acc} - {last_acc} ({count} ta)")
        
    def load_messages(self):
        """Xabarlarni fayllardan yuklash va live emote ro'yxatini tayyorlash."""
        # 1. chats.txt
        try:
            if os.path.exists(CHATS_FILE):
                with open(CHATS_FILE, "r", encoding="utf-8") as f:
                    self.chats_messages = [line.strip() for line in f if line.strip()]
            else:
                default_messages = [
                    "Hello everyone!", "Great stream!", "Loving the content!", "This is awesome!",
                    "Keep it up!", "Amazing gameplay!", "LOL", "Nice!", "Poggers", "Good stuff!",
                    "Epic moment!", "KEKW", "Incredible!", "So good!", "Best streamer!", "monkaW",
                    "PogChamp", "5Head", "EZ Clap", "Let's goooo!"
                ]
                with open(CHATS_FILE, "w", encoding="utf-8") as f:
                    for msg in default_messages:
                        f.write(msg + "\n")
                self.chats_messages = default_messages
        except Exception:
            self.chats_messages = ["Hello!", "Great stream!", "Amazing!"]

        # 2. id.txt
        try:
            if os.path.exists(ID_FILE):
                with open(ID_FILE, "r", encoding="utf-8") as f:
                    self.id_messages = [line.strip() for line in f if line.strip()]
            else:
                self.id_messages = [
                    "всем ку", "стрим огонь", "контент топчик", "вообще кайф", "так держать бро",
                    "тащи дальше", "ахаха", "красиво", "опа занос", "годнота",
                    "вот это момент", "кекв", "нереально просто", "как он это делает", "лучший стример",
                    "щас выдаст", "давай максвин", "сюююдааа", "изи бабки", "погналиии"
                ]
                with open(ID_FILE, "w", encoding="utf-8") as f:
                    for msg in self.id_messages:
                        f.write(msg + "\n")
        except Exception:
            self.id_messages = ["стрим огонь", "контент топчик", "лучший стример"]

        # 3. emotes.txt
        try:
            if os.path.exists(EMOTES_FILE):
                with open(EMOTES_FILE, "r", encoding="utf-8") as f:
                    self.emotes_messages = [line.strip() for line in f if line.strip()]
            else:
                self.emotes_messages = [
                    "[emote:4860044:richrussiankids1eyes]",
                    "[emote:4147900:catKISS]",
                    "[emote:37225:KEKLEO]",
                    "[emote:37226:KEKW]",
                    "[emote:4148144:catblobDance]",
                    "[emote:37245:peepoDJ]",
                    "[emote:5756644:ratJAM]",
                    "[emote:4147914:duckPls]",
                    "[emote:4147884:vibePls]",
                    "[emote:5756668:EZ]",
                    "[emote:5756671:GIGACHAD]",
                    "[emote:37218:Clap]",
                    "[emote:4148074:HYPERCLAP]",
                    "[emote:37233:PogU]",
                    "[emote:37234:Prayge]",
                    "[emote:5756504:NODDERS]",
                    "[emote:3645849:TRUEING]",
                    "[emote:4148081:Sadge]",
                    "[emote:5273247:highCortisol]",
                    "[emote:5882722:BANG]"
                ]
                with open(EMOTES_FILE, "w", encoding="utf-8") as f:
                    for em in self.emotes_messages:
                        f.write(em + "\n")
        except Exception:
            self.emotes_messages = ["[emote:4147900:catKISS]", "[emote:37225:KEKLEO]", "[emote:37226:KEKW]"]

        self.update_active_messages()

    def update_active_messages(self):
        """Hozir tanlangan manbaga qarab faol xabarlar ro'yxatini yangilaydi."""
        source = getattr(self, "msg_source_var", None)
        src_val = source.get() if source else "chats"
        
        if src_val == "id":
            self.messages = self.id_messages
            src_name = "id.txt"
        elif src_val == "emotes":
            self.messages = self.emotes_messages
            src_name = "emotes.txt (Live)"
        elif src_val == "viewer":
            self.messages = []
            src_name = "Faqat Tomosha (Viewer)"
        else:
            self.messages = self.chats_messages
            src_name = "chats.txt"
            
        if hasattr(self, "msg_count_label"):
            count_text = "Chat yozilmaydi" if src_val == "viewer" else f"{len(self.messages)} ta"
            self.msg_count_label.config(text=f"Xabarlar ({src_name}): {count_text}")

    def on_msg_source_changed(self):
        """Foydalanuvchi xabarlar manbasini o'zgartirganda."""
        self.update_active_messages()
        names = {
            "chats": "chats.txt (Odatiy)", 
            "id": "id.txt (Maxsus)", 
            "emotes": "Live Emotes ([emote:id:name])",
            "viewer": "👁️ Faqat Tomosha (Chatsiz / Viewer)"
        }
        cur = names.get(self.msg_source_var.get(), "chats.txt")
        count_text = "Chat yozilmaydi" if self.msg_source_var.get() == "viewer" else f"{len(self.messages)} ta"
        self.log(f"📌 Rejim tanlandi: {cur} ({count_text})")
        
        with self.session_lock:
            active_ids = [sid for sid, status in self.running_sessions.items() if status]
            
        if active_ids:
            if self.msg_source_var.get() == "viewer":
                self.log(f"👁️ Real-vaqt: Barcha {len(active_ids)} ta ochiq brauzer Faqat Tomosha (Viewer) rejimiga o'tdi (Chat to'xtatildi).")
            else:
                channel_name = self.channel_var.get().strip()
                channel_slug = clean_channel_slug(channel_name)
                if self.msg_source_var.get() == "emotes" and channel_slug:
                    chan_emotes = fetch_kick_channel_emotes(channel_slug)
                    if chan_emotes:
                        self.messages = list(dict.fromkeys(self.emotes_messages + chan_emotes))
                self.log(f"💬 Real-vaqt: Barcha {len(active_ids)} ta ochiq brauzer xabar yozish rejimiga ({cur}) o'tdi!")

    def get_work_area(self):
        """Ekranning foydalanish mumkin bo'lgan qismini (taskbarsiz) qaytaradi: (x, y, w, h)."""
        try:
            import ctypes
            import ctypes.wintypes
            rect = ctypes.wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
            screen_w = ctypes.windll.user32.GetSystemMetrics(0)
            screen_h = ctypes.windll.user32.GetSystemMetrics(1)
            return 0, 0, screen_w, max(600, screen_h - 48)
        except Exception:
            return 0, 0, 1920, 1032

    def compute_window_geometry(self, slot_index, size_mode):
        """Tanlangan oyna o'lchami va slot bo'yicha (x, y, w, h) koordinatalarini hisoblaydi."""
        work_x, work_y, work_w, work_h = self.get_work_area()
        if size_mode == "grid_6x2":
            cols, rows = 6, 2
            w = max(240, work_w // cols)
            h = max(300, work_h // rows)
            slot = slot_index % (cols * rows)
            col = slot % cols
            row = slot // cols
            x = work_x + col * w
            y = work_y + row * h
            return x, y, w, h
        if size_mode == "desktop":
            w, h = 1200, 800
            offset = (slot_index % 6) * 30
            x = max(20, (work_w - w) // 2 + offset)
            y = max(20, (work_h - h) // 2 + offset)
            return x, y, w, h
        if size_mode == "medium":
            w, h = 750, 700
            offset = (slot_index % 6) * 30
            x = max(20, (work_w - w) // 2 + offset)
            y = max(20, (work_h - h) // 2 + offset)
            return x, y, w, h
        # iphone15
        w = 420
        h = min(840, max(550, work_h - 60))
        gap = 10
        max_cols = max(1, (work_w - 40) // (w + gap))
        col = slot_index % max_cols
        row = (slot_index // max_cols) % 2
        x = work_x + 20 + col * (w + gap)
        y = work_y + 20 + row * 40
        return x, y, w, h

    def on_window_size_changed(self):
        """Foydalanuvchi oyna o'lchamini o'zgartirganda real-vaqtda barcha ochiq brauzerlarni o'sha o'lchamga keltiradi."""
        size_choice = self.window_size_var.get()
        names = {
            "grid_6x2": "🔲 6x2 Grid (12 ta: 2 qator x 6 ustun)",
            "iphone15": "📱 iPhone 15 (Telefon: 420x840)",
            "desktop": "💻 Katta (Desktop: 1200x800)",
            "medium": "🖥️ O'rtacha (750x700)"
        }
        self.log(f"📐 Oyna o'lchami tanlandi: {names.get(size_choice, size_choice)}")
        
        with self.session_lock:
            running_procs = list(self.chrome_processes.items())
            
        if running_procs:
            for i, (session_id, proc) in enumerate(running_procs):
                if proc and proc.pid:
                    x, y, w, h = self.compute_window_geometry(i, size_choice)
                    set_chrome_window_geometry(proc.pid, x, y, w, h)

            self.log(f"📐 Barcha {len(running_procs)} ta ochiq brauzer darhol {names.get(size_choice, size_choice)} o'lchamiga keltirildi!")
            
    def load_cookie_files(self):
        """Mavjud cookie fayllarni tartibli yuklash (acc1, acc2, acc3 ...)."""
        if os.path.exists(COOKIE_FOLDER):
            raw_files = glob.glob(os.path.join(COOKIE_FOLDER, "*.json"))
            self.cookie_files = sorted(
                raw_files,
                key=lambda x: [int(c) if c.isdigit() else c for c in re.split(r'(\d+)', x)]
            )
        else:
            os.makedirs(COOKIE_FOLDER, exist_ok=True)
            self.cookie_files = []
            
    def log(self, message):
        """Status oynasiga xabar yozish."""
        timestamp = time.strftime("%H:%M:%S")
        log_message = f"[{timestamp}] {message}\n"
        
        def update_gui():
            self.status_text.insert(tk.END, log_message)
            self.status_text.see(tk.END)
            
        self.root.after(0, update_gui)
        logging.info(message)
        
    def update_sessions_display(self):
        """Faol sessiyalar ro'yxatini yangilash."""
        with self.session_lock:
            active_sessions = [sid for sid, status in self.running_sessions.items() if status]
            if active_sessions:
                text = f"Faol Sessiyalar: {', '.join(active_sessions)} (Jami: {len(active_sessions)} ta)"
                color = "#28a745"
            else:
                text = "Hozirda faol sessiyalar yo'q"
                color = "#6c757d"
                
        def update_gui():
            self.sessions_label.config(text=text, foreground=color)
        self.root.after(0, update_gui)

    def start_all_sessions_now(self):
        """Mavjud BARCHA akkauntlarni bir vaqtning o'zida parallel ishga tushirish!"""
        if not self.cookie_files:
            messagebox.showerror("Xatolik", f"'{COOKIE_FOLDER}' papkasida hech qanday cookie topilmadi!")
            return
        self._syncing_range = True
        self.range_start_var.set(1)
        self.range_end_var.set(len(self.cookie_files))
        self.sessions_var.set(len(self.cookie_files))
        self._syncing_range = False
        self.update_range_preview()
        self.startup_delay_var.set(0)
        self.mode_var.set("parallel")
        self.start_sessions()

    def start_viewer_mode(self):
        """1-klik bilan Faqat Tomosha (Viewer / Chatsiz) rejimini ishga tushirish yoki ochiq brauzerlarni darhol unga o'tkazish!"""
        if not self.cookie_files:
            messagebox.showerror("Xatolik", f"'{COOKIE_FOLDER}' papkasida hech qanday cookie topilmadi!")
            return
        self.msg_source_var.set("viewer")
        self.on_msg_source_changed()
        self.mode_var.set("parallel")
        self.start_sessions()

    def start_sessions(self):
        """Bot sessiyalarini ishga tushirish yoki real-vaqtda parametrlarni yangilash."""
        channel_name = self.channel_var.get().strip()
        if not channel_name:
            messagebox.showerror("Kanal kiritilmadi", "Iltimos, Target Channel (Streamer) nomini kiriting!\nMasalan: zloyn yoki richrussiankids")
            return

        if not self.cookie_files:
            messagebox.showerror("Xatolik", f"'{COOKIE_FOLDER}' papkasida cookie fayllar topilmadi!")
            return
            
        self.update_active_messages()
        
        src_mode = self.msg_source_var.get()
        channel_slug = clean_channel_slug(channel_name)
        
        # Agar Live Emotes tanlangan bo'lsa, kanalning o'ziga xos emotelarini ham yuklaymiz
        if src_mode == "emotes":
            chan_emotes = fetch_kick_channel_emotes(channel_slug)
            if chan_emotes:
                combined = list(dict.fromkeys(self.emotes_messages + chan_emotes))
                self.messages = combined
                self.log(f"🎭 '{channel_slug}' kanali va global live emotelari yuklandi ({len(self.messages)} ta)!")

        # Chatsiz Viewer rejimida messages bo'sh bo'lishi tabiiy
        if src_mode != "viewer" and not self.messages:
            messagebox.showerror("Xatolik", f"Tanlangan manbada xabarlar topilmadi!")
            return
            
        available_accounts = len(self.cookie_files)
        try:
            start_num = self.range_start_var.get()
        except (tk.TclError, ValueError):
            start_num = 1
        try:
            end_num = self.range_end_var.get()
        except (tk.TclError, ValueError):
            try:
                end_num = start_num + self.sessions_var.get() - 1
            except (tk.TclError, ValueError):
                end_num = available_accounts

        start_num = max(1, min(start_num, available_accounts))
        end_num = max(start_num, min(end_num, available_accounts))
        num_sessions = end_num - start_num + 1

        self._syncing_range = True
        self.range_start_var.set(start_num)
        self.range_end_var.set(end_num)
        self.sessions_var.set(num_sessions)
        self._syncing_range = False
        self.update_range_preview()

        start_idx = start_num - 1
        end_idx = end_num
        indexed_cookies = [(idx, self.cookie_files[idx]) for idx in range(start_idx, end_idx)]
        first_acc = os.path.basename(indexed_cookies[0][1]).replace(".json", "")
        last_acc = os.path.basename(indexed_cookies[-1][1]).replace(".json", "")
            
        src_names = {
            "chats": "chats.txt (Odatiy)", 
            "id": "id.txt (Maxsus)", 
            "emotes": "Live Emotes ([emote:id:name])",
            "viewer": "👁️ Faqat Tomosha (Chatsiz / Viewer)"
        }
        src_desc = src_names.get(src_mode, "chats.txt")
        min_interval = self.min_interval_var.get()
        max_interval = self.max_interval_var.get()
        is_parallel = (self.mode_var.get() == "parallel")
        
        # 1. BRAUZERLAR ALLAQACHON OCHIQ BO'LSA - REAL VAQTDA YANGILASH:
        with self.session_lock:
            active_ids = [sid for sid, status in self.running_sessions.items() if status]
            
        if active_ids:
            self.log(f"==================================================")
            self.log(f"⚡ REAL-VAQTDA YANGILANDI! (Brauzerlar yopilmaydi)")
            self.log(f"🎯 Maqsadli kanal: Kick.com/{channel_slug}")
            if src_mode == "viewer":
                self.log(f"👁️ Rejim: FAOL TOMOSHA (Chat yozilmaydi, faqat tomosha qilinadi)")
            else:
                self.log(f"💬 Rejim: {src_desc} ({len(self.messages)} ta xabar)")
                self.log(f"⏱️ Xabar intervali: {min_interval}-{max_interval} sekund")
            self.log(f"🖥️ Ochiq brauzerlar soni: {len(active_ids)} ta")
            self.log(f"==================================================")
            
            # Agar foydalanuvchi oralig'i bo'yicha hali ochilmagan brauzerlar bo'lsa:
            with self.session_lock:
                extra_cookies = [(idx, cf) for idx, cf in indexed_cookies if cf not in self.active_cookie_files]
                base_slot = len(self.active_cookie_files)
            if extra_cookies:
                self.log(f"🚀 Qo'shimcha {len(extra_cookies)} ta brauzer ({start_num}-{end_num} oraliqdan) parallel qo'shilmoqda...")
                for pos, (idx, cookie_file) in enumerate(extra_cookies):
                    session_id = f"session_{idx+1}"
                    thread = threading.Thread(target=self.run_fast_session, args=(session_id, cookie_file, idx, base_slot + pos))
                    thread.daemon = True
                    with self.session_lock:
                        self.session_threads[session_id] = thread
                    thread.start()
                    time.sleep(0.1)

            self.start_button.config(state="normal")
            self.viewer_button.config(state="normal")
            self.start_all_button.config(state="normal")
            self.stop_button.config(state="normal")
            return
            
        # 2. BIRINCHI MARTA ISHGA TUSHIRISH (Brauzerlar hali ochilmagan):
        self.global_stop_event.clear()
        self.rotation_stop_event.clear()

        if self.auto_rotate_var.get():
            self.start_button.config(state="normal")
            self.viewer_button.config(state="normal")
            self.start_all_button.config(state="normal")
            self.stop_button.config(state="normal")
            self._start_rotation_controller(start_num, channel_slug, src_mode, src_desc, min_interval, max_interval, is_parallel)
            return

        self._launch_batch(start_num, end_num, indexed_cookies, channel_slug, src_mode, src_desc, min_interval, max_interval, is_parallel)

    def _launch_batch(self, start_num, end_num, indexed_cookies, channel_slug, src_mode, src_desc, min_interval, max_interval, is_parallel):
        """Tanlangan guruhdagi brauzerlarni ishga tushiradi."""
        num_sessions = len(indexed_cookies)
        first_acc = os.path.basename(indexed_cookies[0][1]).replace(".json", "")
        last_acc = os.path.basename(indexed_cookies[-1][1]).replace(".json", "")

        self.log(f"==================================================")
        self.log(f"⚡ Boshlanmoqda: {num_sessions} ta bot sessiyasi ({start_num} - {end_num} oraliq: {first_acc} .. {last_acc})...")
        self.log(f"🎯 Maqsadli kanal: Kick.com/{channel_slug}")
        if src_mode == "viewer":
            self.log(f"👁️ Rejim: FAOL TOMOSHA (Chat yozilmaydi, online stream ko'riladi)")
        else:
            self.log(f"🎭 Xabarlar manbasi: {src_desc} ({len(self.messages)} ta)")
            self.log(f"⏱️ Xabar intervali: {min_interval}-{max_interval} sekund")
        self.log(f"⏳ Delay (kechikish): {self.startup_delay_var.get()} sekund")
        self.log(f"🚀 Rejim: {'PARALLEL (Barchasi bir vaqtda!)' if is_parallel else 'Ketma-ket (Sequential)'}")
        win_size_name = {
            "grid_6x2": "🔲 6x2 Grid (12 ta: 2 qator x 6 ustun)",
            "iphone15": "📱 iPhone 15 (Ixcham telefon: 420x840)",
            "desktop": "💻 Katta (Desktop: 1200x800)",
            "medium": "🖥️ O'rtacha (750x700)"
        }.get(self.window_size_var.get(), "6x2 Grid")
        self.log(f"🖥️ Oyna ko'rinishi: {win_size_name}")
        self.log(f"💡 Real-vaqt: Streamer yoki rejimni brauzerni yopmasdan istalgan payt o'zgartirishingiz mumkin!")
        self.log(f"==================================================")
        
        self.start_button.config(state="normal")
        self.viewer_button.config(state="normal")
        self.start_all_button.config(state="normal")
        self.stop_button.config(state="normal")
        
        if is_parallel:
            self.start_sessions_concurrent(indexed_cookies)
        else:
            self.start_sessions_sequential(indexed_cookies)

    def _stop_running_browsers_sync(self):
        """Faqat ochiq brauzerlarni yopadi (Avto-almashish siklini to'xtatmasdan)."""
        self.global_stop_event.set()
        with self.session_lock:
            for stop_event in self.stop_events.values():
                stop_event.set()
            for ws in self.ws_connections.values():
                try:
                    ws.close()
                except Exception:
                    pass
            self.ws_connections.clear()
            for proc in self.chrome_processes.values():
                try:
                    proc.terminate()
                except Exception:
                    pass
            self.chrome_processes.clear()
            threads = list(self.session_threads.values())

        for thread in threads:
            thread.join(timeout=3)

        with self.session_lock:
            self.running_sessions.clear()
            self.stop_events.clear()
            self.session_threads.clear()
            self.active_cookie_files.clear()
        self.root.after(0, self.update_sessions_display)

    def _start_rotation_controller(self, initial_start, channel_slug, src_mode, src_desc, min_interval, max_interval, is_parallel):
        """Belgilangan daqiqadan keyin avtomatik keyingi akkauntlar guruhiga o'tadi."""
        try:
            rotate_minutes = max(1, self.rotate_minutes_var.get())
        except (tk.TclError, ValueError):
            rotate_minutes = 60
        try:
            batch_size = max(1, self.rotate_batch_var.get())
        except (tk.TclError, ValueError):
            batch_size = 10

        def rotation_worker():
            total = len(self.cookie_files)
            cur_start = max(1, min(initial_start, total))

            while not self.rotation_stop_event.is_set():
                cur_end = min(total, cur_start + batch_size - 1)
                indexed_cookies = [(idx, self.cookie_files[idx]) for idx in range(cur_start - 1, cur_end)]

                def sync_gui_range(s=cur_start, e=cur_end):
                    self._syncing_range = True
                    self.range_start_var.set(s)
                    self.range_end_var.set(e)
                    self.sessions_var.set(e - s + 1)
                    self._syncing_range = False
                    self.update_range_preview()
                self.root.after(0, sync_gui_range)

                self.global_stop_event.clear()
                self.log(f"🔄 AVTO-ALMASHISH: {cur_start}-{cur_end} guruh ishga tushmoqda ({rotate_minutes} daqiqa)...")
                self._launch_batch(cur_start, cur_end, indexed_cookies, channel_slug, src_mode, src_desc, min_interval, max_interval, is_parallel)

                total_sec = rotate_minutes * 60
                for elapsed in range(total_sec):
                    if self.rotation_stop_event.is_set():
                        return
                    rem = total_sec - elapsed
                    mins, secs = divmod(rem, 60)
                    status_txt = f"Faol guruh: {cur_start}-{cur_end} | Keyingi almashish: {mins:02d}:{secs:02d}"
                    self.root.after(0, lambda t=status_txt: self.rotate_status_label.config(text=t, foreground="#28a745"))
                    time.sleep(1)

                if self.rotation_stop_event.is_set():
                    return

                self.log(f"⏰ {rotate_minutes} daqiqa tugadi! {cur_start}-{cur_end} yopilmoqda, keyingi guruhga o'tilmoqda...")
                self._stop_running_browsers_sync()
                time.sleep(1)

                next_start = cur_end + 1
                if next_start > total:
                    if self.rotate_loop_var.get():
                        next_start = 1
                        self.log("🔁 Barcha guruhlar tugadi, 1-akkauntdan qayta boshlanmoqda...")
                    else:
                        self.log("✅ Avto-almashish: Barcha akkaunt guruhlari yakunlandi!")
                        self.root.after(0, lambda: self.rotate_status_label.config(text="Holat: Yakunlandi", foreground="#007acc"))
                        self.root.after(0, lambda: self.stop_button.config(state="disabled"))
                        return
                cur_start = next_start

        self.rotation_thread = threading.Thread(target=rotation_worker, daemon=True)
        self.rotation_thread.start()
            
    def start_sessions_sequential(self, indexed_cookies):
        """Ketma-ket navbat bilan ishga tushirish."""
        def sequential_starter():
            delay = self.startup_delay_var.get()
            for pos, (idx, cookie_file) in enumerate(indexed_cookies):
                if self.global_stop_event.is_set():
                    break
                session_id = f"session_{idx+1}"
                
                thread = threading.Thread(target=self.run_fast_session, args=(session_id, cookie_file, idx, pos))
                thread.daemon = True
                with self.session_lock:
                    self.session_threads[session_id] = thread
                thread.start()
                
                wait_sec = max(1, delay)
                if pos < len(indexed_cookies) - 1:
                    time.sleep(wait_sec)
                        
        starter_thread = threading.Thread(target=sequential_starter)
        starter_thread.daemon = True
        starter_thread.start()
        
    def start_sessions_concurrent(self, indexed_cookies):
        """Barcha tanlangan sessiyalarni BIR VAQTNING O'ZIDA soniyalar ichida ishga tushirish!"""
        def concurrent_launcher():
            delay_step = self.startup_delay_var.get()
            for pos, (idx, cookie_file) in enumerate(indexed_cookies):
                if self.global_stop_event.is_set():
                    break
                session_id = f"session_{idx+1}"
                
                # sub.py kabi bevosita tezkor Chrome ochish (kutish yo'q!)
                thread = threading.Thread(target=self.run_fast_session, args=(session_id, cookie_file, idx, pos))
                thread.daemon = True
                with self.session_lock:
                    self.session_threads[session_id] = thread
                thread.start()
                
                if delay_step > 0:
                    time.sleep(delay_step)
                else:
                    time.sleep(0.1) # Portlar to'qnashmasligi uchun 0.1s
                    
        launcher_thread = threading.Thread(target=concurrent_launcher)
        launcher_thread.daemon = True
        launcher_thread.start()

    def run_fast_session(self, session_id, cookie_file, index, slot_index=None):
        """
        Bitta bot sessiyasini bevosita Chrome + CDP orqali tezkor (0.1 soniyada!) ochish va boshqarish.
        """
        stop_event = threading.Event()
        with self.session_lock:
            self.stop_events[session_id] = stop_event
            self.running_sessions[session_id] = True
            self.active_cookie_files.add(cookie_file)
            
        self.update_sessions_display()

        acc_name = os.path.basename(cookie_file).replace(".json", "")
        self.log(f"{session_id}: Ishga tushmoqda [{acc_name}]...")
        
        proc = None
        ws = None
        
        try:
            profile_dir = os.path.abspath(os.path.join(PROFILES_DIR, acc_name))
            os.makedirs(profile_dir, exist_ok=True)
            fix_profile_window_placement(profile_dir)

            size_choice = getattr(self, "window_size_var", None)
            size_mode = size_choice.get() if size_choice else "grid_6x2"
            pos_slot = index if slot_index is None else slot_index
            center_x, center_y, win_w, win_h = self.compute_window_geometry(pos_slot, size_mode)

            channel_name = self.channel_var.get().strip()
            channel_slug = clean_channel_slug(channel_name)
            if not channel_slug:
                channel_slug = "richrussiankids"

            target_url = f"https://kick.com/{channel_slug}"
            port = BASE_DEBUG_PORT + index

            # sub.py kabi to'g'ridan-to'g'ri Chrome jarayonini ochish (0.01 soniyada ochiladi!)
            chrome_cmd = [
                self.chrome_exe,
                f"--remote-debugging-port={port}",
                f"--user-data-dir={profile_dir}",
                "--hide-crash-restore-bubble",
                "--no-first-run",
                "--no-default-browser-check",
                f"--window-size={win_w},{win_h}",
                f"--window-position={center_x},{center_y}",
                target_url
            ]

            proc = subprocess.Popen(chrome_cmd)
            with self.session_lock:
                self.chrome_processes[session_id] = proc

            # Chrome ochilgach, Win32 API orqali oynaning iPhone 15 o'lchamini kafolatlash
            threading.Thread(target=lambda: (time.sleep(1.2), set_chrome_window_geometry(proc.pid, center_x, center_y, win_w, win_h)), daemon=True).start()

            self.log(f"{session_id} [{acc_name}]: {target_url} tezkor ochildi! (Port: {port})")

            # WebSocket debugger portiga ulanish (CDP)
            port_ready = False
            for _ in range(15):
                if stop_event.is_set() or self.global_stop_event.is_set():
                    return
                try:
                    r = requests.get(f"http://127.0.0.1:{port}/json", timeout=1)
                    if r.status_code == 200:
                        tabs = r.json()
                        target_tab = [t for t in tabs if t.get('type') == 'page' and 'kick.com' in t.get('url', '')]
                        if not target_tab and tabs:
                            target_tab = [t for t in tabs if t.get('type') == 'page']
                        if target_tab:
                            ws_url = target_tab[0]['webSocketDebuggerUrl']
                            ws = websocket.create_connection(ws_url, timeout=5)
                            port_ready = True
                            with self.session_lock:
                                self.ws_connections[session_id] = ws
                            break
                except Exception:
                    time.sleep(0.5)

            if not port_ready or not ws:
                raise Exception(f"Chrome CDP portiga ({port}) ulanib bo'lmadi")

            self.log(f"{session_id} [{acc_name}]: Doimiy profil orqali BIRDANIGA LOGIN holatda ochildi! 🚀")

            # Chat maydoni tayyorligini va Cloudflare holatini tekshirish
            login_verified = False
            cf_alerted = False

            # Tekshiruv va Qoidalar tasdiqlash skripti
            status_js = """
            (() => {
                let title = (document.title || '').toLowerCase();
                let body = (document.body ? document.body.innerText || '' : '').toLowerCase();

                // 1. Cloudflare bormi?
                if (title.includes('just a moment') || body.includes('checking your browser') || body.includes('cloudflare')) {
                    return 'cloudflare';
                }

                // 2. Chat qoidalari (Accept/Agree) bo'lsa bosish
                let allBtns = Array.from(document.querySelectorAll('button'));
                let ruleBtn = allBtns.find(b => {
                    let t = (b.innerText || '').toLowerCase().trim();
                    return ['accept', 'agree', 'got it', 'принять', 'понятно', 'согласен'].some(w => t.includes(w));
                });
                if (ruleBtn) {
                    ruleBtn.click();
                }

                // 3. Chat maydoni bormi? (Ixcham/telefon o'lchamda chat yopiq bo'lsa, uni ochish)
                let chatInput = document.querySelector('.editor-paragraph, [data-testid="chat-input"], #chatroom-input, textarea, div[contenteditable="true"]');
                if (!chatInput) {
                    let openChatBtn = allBtns.find(b => {
                        let aria = (b.getAttribute('aria-label') || '').toLowerCase();
                        let testid = (b.getAttribute('data-testid') || '').toLowerCase();
                        let t = (b.innerText || '').toLowerCase().trim();
                        return (aria.includes('chat') || testid.includes('chat') || t === 'chat') && !b.disabled;
                    });
                    if (openChatBtn) {
                        openChatBtn.click();
                    }
                    chatInput = document.querySelector('.editor-paragraph, [data-testid="chat-input"], #chatroom-input, textarea, div[contenteditable="true"]');
                }
                if (chatInput) return 'ready';

                return 'loading';
            })()
            """

            for _ in range(40): # 60 soniyagacha tekshiradi
                if stop_event.is_set() or self.global_stop_event.is_set():
                    return
                try:
                    ws.send(json.dumps({'id': 10, 'method': 'Runtime.evaluate', 'params': {'expression': status_js, 'returnByValue': True}}))
                    resp = json.loads(ws.recv())
                    val = resp.get('result', {}).get('result', {}).get('value', 'loading')

                    if val == 'cloudflare':
                        if not cf_alerted:
                            self.log(f"{session_id} [{acc_name}]: ⚠️ Cloudflare tekshiruvi! Iltimos ekrandagi brauzerda tasdiqlang...")
                            cf_alerted = True
                    elif val == 'ready':
                        login_verified = True
                        break
                except Exception:
                    pass
                time.sleep(1.5)

            if not login_verified:
                self.log(f"{session_id} [{acc_name}]: Sahifa ochildi...")
            else:
                self.log(f"{session_id} [{acc_name}]: ✅ Sahifa tayyor!")

            # 🔄 Dasturning yagona real-vaqtda boshqariluvchi tsikli (Viewer <-> Chat <-> Emotes <-> Channel Switch)
            session_channel = channel_slug
            last_mode = None
            watch_sec = 0
            message_count = 0

            mute_js = """
            (() => {
                let v = document.querySelector('video');
                if (v) {
                    v.muted = true;
                    if (v.paused) v.play().catch(()=>{});
                    return true;
                }
                return false;
            })()
            """

            while not stop_event.is_set() and not self.global_stop_event.is_set():
                # 1. STREAMER KANALINI ALMASHTIRISHNI TEKSHIRISH
                target_channel = clean_channel_slug(self.channel_var.get())
                if target_channel and target_channel != session_channel:
                    self.log(f"{session_id} [{acc_name}]: 🔄 Streamer almashtirilmoqda: Kick.com/{target_channel} (Brauzer yopilmaydi)...")
                    session_channel = target_channel
                    try:
                        nav_js = f"window.location.href = 'https://kick.com/{session_channel}';"
                        ws.send(json.dumps({'id': 100, 'method': 'Runtime.evaluate', 'params': {'expression': nav_js}}))
                        try:
                            ws.recv()
                        except Exception:
                            pass
                        time.sleep(2)
                        
                        # Yangi sahifada video/chat yuklanishini kutish
                        for _ in range(12):
                            if stop_event.is_set() or self.global_stop_event.is_set():
                                break
                            try:
                                ws.send(json.dumps({'id': 101, 'method': 'Runtime.evaluate', 'params': {'expression': status_js, 'returnByValue': True}}))
                                resp = json.loads(ws.recv())
                                val = resp.get('result', {}).get('result', {}).get('value', 'loading')
                                if val in ['ready', 'loading']:
                                    break
                            except Exception:
                                pass
                            time.sleep(1)
                        self.log(f"{session_id} [{acc_name}]: ✅ Kick.com/{session_channel} sahifasiga muvaffaqiyatli o'tildi!")
                    except Exception as ex:
                        self.log(f"{session_id} [{acc_name}]: Kanalga o'tishda ogohlantirish: {ex}")
                    continue

                # 2. REJIM O'ZGARISHINI TEKSHIRISH (Viewer vs Chat/ID/Emotes)
                current_mode = self.msg_source_var.get()
                if current_mode != last_mode:
                    last_mode = current_mode
                    if current_mode == "viewer":
                        self.log(f"{session_id} [{acc_name}]: 👁️ Faqat Tomosha (Viewer) rejimiga o'tildi (Chat to'xtatildi, stream ko'rilmoqda).")
                    else:
                        self.log(f"{session_id} [{acc_name}]: 💬 Xabar yozish rejimiga ({current_mode}) o'tildi.")

                # 3. REJIMGA MOS HARAKAT:
                if current_mode == "viewer":
                    # Faqat stream tomosha qilish (video play va mute holatida)
                    try:
                        ws.send(json.dumps({'id': 30, 'method': 'Runtime.evaluate', 'params': {'expression': mute_js, 'returnByValue': True}}))
                        ws.recv()
                    except Exception:
                        pass

                    if stop_event.wait(3) or self.global_stop_event.is_set():
                        break
                    watch_sec += 3
                    if watch_sec % 60 == 0:
                        self.log(f"{session_id} [{acc_name}]: 👁️ Kick.com/{session_channel} tomosha qilinmoqda ({watch_sec // 60} daqiqa bo'ldi)...")

                else:
                    # Chat, ID yoki Live Emotes yuborish
                    sent_ok = self.send_cdp_message(ws, session_id, acc_name)
                    if sent_ok:
                        message_count += 1
                        if message_count % 5 == 0 or message_count == 1:
                            self.log(f"{session_id} [{acc_name}]: Jami {message_count} ta xabar yetkazildi.")
                    else:
                        time.sleep(1.2)

                    min_wait = max(1, self.min_interval_var.get())
                    max_wait = max(min_wait, self.max_interval_var.get())
                    wait_time = random.uniform(min_wait, max_wait)

                    if stop_event.wait(wait_time) or self.global_stop_event.is_set():
                        break

        except Exception as e:
            self.log(f"{session_id} [{acc_name}]: Xatolik - {str(e)}")

        finally:
            if ws:
                try:
                    ws.close()
                except Exception:
                    pass
            if proc:
                try:
                    proc.terminate()
                except Exception:
                    pass

            with self.session_lock:
                self.running_sessions[session_id] = False
                self.active_cookie_files.discard(cookie_file)

            self.log(f"{session_id} [{acc_name}]: Sessiya yakunlandi.")
            self.root.after(100, self.update_sessions_display)

    def dispatch_enter_and_click_send(self, ws):
        """Kick chatida xabarni jo'natish: ham Chat tugmasini bosadi, ham Enter klavishini jo'natadi."""
        try:
            # 1. Chat tugmasini bosish
            click_btn_js = """
            (() => {
                let btn = document.querySelector('#send-message-button, button.chat-entry-send-button, [data-testid="send-message-button"]');
                if (btn && !btn.disabled) {
                    btn.click();
                    return true;
                }
                let allBtns = Array.from(document.querySelectorAll('button'));
                let chatBtn = allBtns.find(b => (b.innerText || '').trim().toLowerCase() === 'chat' && !b.disabled);
                if (chatBtn) {
                    chatBtn.click();
                    return true;
                }
                return false;
            })()
            """
            ws.send(json.dumps({'id': 50, 'method': 'Runtime.evaluate', 'params': {'expression': click_btn_js, 'returnByValue': True}}))
            ws.recv()

            # 2. Enter klavishini bosish (Key down & Key up)
            ws.send(json.dumps({
                'id': 51,
                'method': 'Input.dispatchKeyEvent',
                'params': {'type': 'keyDown', 'key': 'Enter', 'code': 'Enter', 'windowsVirtualKeyCode': 13}
            }))
            ws.recv()
            ws.send(json.dumps({
                'id': 52,
                'method': 'Input.dispatchKeyEvent',
                'params': {'type': 'keyUp', 'key': 'Enter', 'code': 'Enter', 'windowsVirtualKeyCode': 13}
            }))
            ws.recv()
        except Exception:
            pass

    def clear_chat_input_cdp(self, ws):
        """Chat input maydonini tozalash."""
        try:
            clear_js = """
            (() => {
                let el = document.querySelector('.editor-paragraph, [data-testid="chat-input"], #chatroom-input, textarea, div[contenteditable="true"]');
                if (el) {
                    el.focus();
                    document.execCommand('selectAll', false, null);
                    document.execCommand('delete', false, null);
                    if (el.innerHTML !== undefined) el.innerHTML = '';
                    if (el.value !== undefined) el.value = '';
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                }
            })()
            """
            ws.send(json.dumps({'id': 60, 'method': 'Runtime.evaluate', 'params': {'expression': clear_js, 'returnByValue': True}}))
            ws.recv()
        except Exception:
            pass

    def send_cdp_message(self, ws, session_id, acc_name=""):
        """
        CDP orqali xabarni xavfsiz va Rate Limit / Slow Mode nazorati bilan yuboradi.
        """
        try:
            if not self.messages or not ws:
                return False

            # 1. Chat input borligini va oldingi xabar turib qolmaganini tekshirish
            check_js = """
            (() => {
                let el = document.querySelector('.editor-paragraph, [data-testid="chat-input"], #chatroom-input, textarea, div[contenteditable="true"]');
                if (!el) {
                    let allBtns = Array.from(document.querySelectorAll('button'));
                    let openChatBtn = allBtns.find(b => {
                        let aria = (b.getAttribute('aria-label') || '').toLowerCase();
                        let testid = (b.getAttribute('data-testid') || '').toLowerCase();
                        let t = (b.innerText || '').toLowerCase().trim();
                        return (aria.includes('chat') || testid.includes('chat') || t === 'chat') && !b.disabled;
                    });
                    if (openChatBtn) {
                        openChatBtn.click();
                    }
                    el = document.querySelector('.editor-paragraph, [data-testid="chat-input"], #chatroom-input, textarea, div[contenteditable="true"]');
                }
                if (!el) return { found: false };
                let text = (el.innerText || el.textContent || el.value || '').trim();
                return { found: true, text: text };
            })()
            """
            ws.send(json.dumps({'id': 20, 'method': 'Runtime.evaluate', 'params': {'expression': check_js, 'returnByValue': True}}))
            res = json.loads(ws.recv()).get('result', {}).get('result', {}).get('value', {})
            if not res.get('found'):
                return False

            existing_text = res.get('text', '')
            if existing_text:
                # Oldingi xabar hali turibdi (Rate limit / Slow mode)
                self.dispatch_enter_and_click_send(ws)
                time.sleep(0.4)

                ws.send(json.dumps({'id': 21, 'method': 'Runtime.evaluate', 'params': {'expression': check_js, 'returnByValue': True}}))
                r2 = json.loads(ws.recv()).get('result', {}).get('result', {}).get('value', {})
                if r2.get('text'):
                    self.log(f"{session_id} [{acc_name}]: ⏳ Rate Limit / Slow mode faol, ochilishi kutilmoqda...")
                    for _ in range(3):
                        time.sleep(1)
                        self.dispatch_enter_and_click_send(ws)
                        ws.send(json.dumps({'id': 22, 'method': 'Runtime.evaluate', 'params': {'expression': check_js, 'returnByValue': True}}))
                        r3 = json.loads(ws.recv()).get('result', {}).get('result', {}).get('value', {})
                        if not r3.get('text'):
                            break

                # Agar shunda ham ketmasa, eski xabarni tozalab, ustma-ust yig'ilib ketishini to'xtatamiz
                ws.send(json.dumps({'id': 23, 'method': 'Runtime.evaluate', 'params': {'expression': check_js, 'returnByValue': True}}))
                r4 = json.loads(ws.recv()).get('result', {}).get('result', {}).get('value', {})
                if r4.get('text'):
                    self.clear_chat_input_cdp(ws)
                    time.sleep(0.2)

            # 2. Yangi xabarni tanlash (Emotelar MAXIMUM 2 ta)
            if self.msg_source_var.get() == "emotes":
                e1 = random.choice(self.messages)
                if random.random() < 0.35:
                    e2 = random.choice(self.messages)
                    message = f"{e1} {e2}"
                else:
                    message = e1
            else:
                message = random.choice(self.messages)

            # 3. Chat inputga yozish
            type_js = f"""
            (() => {{
                let el = document.querySelector('.editor-paragraph, [data-testid="chat-input"], #chatroom-input, textarea, div[contenteditable="true"]');
                if (!el) return false;
                el.focus();
                document.execCommand('selectAll', false, null);
                document.execCommand('delete', false, null);
                document.execCommand('insertText', false, {json.dumps(message)});
                el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                return true;
            }})()
            """
            ws.send(json.dumps({'id': 30, 'method': 'Runtime.evaluate', 'params': {'expression': type_js, 'returnByValue': True}}))
            ws.recv()
            time.sleep(0.2)

            # 4. Yuborish (Enter va Chat tugmasi)
            self.dispatch_enter_and_click_send(ws)
            time.sleep(0.5)

            # 5. Xabar yuborilganini tekshirish (input bo'shadimi?)
            ws.send(json.dumps({'id': 35, 'method': 'Runtime.evaluate', 'params': {'expression': check_js, 'returnByValue': True}}))
            check_after = json.loads(ws.recv()).get('result', {}).get('result', {}).get('value', {})
            name_tag = f" [{acc_name}]" if acc_name else ""
            icon = "🎭" if self.msg_source_var.get() == "emotes" else "💬"

            if not check_after.get('text'):
                self.log(f"{session_id}{name_tag}: {icon} '{message}'")
                return True
            else:
                # Agar hali ham matn tursa, biroz kutib yana bir bor yuborishni urinamiz
                time.sleep(1.0)
                self.dispatch_enter_and_click_send(ws)
                ws.send(json.dumps({'id': 36, 'method': 'Runtime.evaluate', 'params': {'expression': check_js, 'returnByValue': True}}))
                check2 = json.loads(ws.recv()).get('result', {}).get('result', {}).get('value', {})
                if not check2.get('text'):
                    self.log(f"{session_id}{name_tag}: {icon} '{message}'")
                    return True
                else:
                    self.log(f"{session_id}{name_tag}: ⏳ Xabar navbatda turibdi (Rate limit / Slow mode)...")
                    return False

        except Exception:
            return False

    def stop_all_sessions(self):
        """Barcha ishlayotgan sessiyalarni to'xtatish."""
        self.log("Barcha sessiyalar to'xtatilmoqda...")
        self.rotation_stop_event.set()
        self.global_stop_event.set()
        if hasattr(self, "rotate_status_label"):
            self.rotate_status_label.config(text="Holat: O'chiq", foreground="#6c757d")
        
        with self.session_lock:
            for stop_event in self.stop_events.values():
                stop_event.set()
                
            for ws in self.ws_connections.values():
                try:
                    ws.close()
                except Exception:
                    pass
            self.ws_connections.clear()

            for proc in self.chrome_processes.values():
                try:
                    proc.terminate()
                except Exception:
                    pass
            self.chrome_processes.clear()

        self.start_button.config(state="normal")
        self.viewer_button.config(state="normal")
        self.start_all_button.config(state="normal")
        self.stop_button.config(state="disabled")
        
        def cleanup():
            with self.session_lock:
                threads = list(self.session_threads.values())
            for thread in threads:
                thread.join(timeout=3)
                
            with self.session_lock:
                self.running_sessions.clear()
                self.stop_events.clear()
                self.session_threads.clear()
                self.active_cookie_files.clear()
                
            self.root.after(100, self.update_sessions_display)
            self.log("Barcha sessiyalar to'xtatildi.")
            
        cleanup_thread = threading.Thread(target=cleanup)
        cleanup_thread.daemon = True
        cleanup_thread.start()
        
    def on_closing(self):
        """Oyna yopilganda to'xtatish."""
        active_sessions = [s for s in self.running_sessions.values() if s]
        if active_sessions:
            if messagebox.askokcancel("Chiqish", "Barcha sessiyalarni to'xtatib chiqasizmi?"):
                self.stop_all_sessions()
                self.root.after(1500, self.root.destroy)
        else:
            self.root.destroy()

def main():
    os.makedirs(COOKIE_FOLDER, exist_ok=True)
    os.makedirs(PROFILES_DIR, exist_ok=True)
    
    if not os.path.exists(CHATS_FILE):
        default_messages = [
            "Hello everyone!", "Great stream!", "Loving the content!", "This is awesome!",
            "Keep it up!", "Amazing gameplay!", "LOL", "Nice!", "Poggers", "Good stuff!",
            "Epic moment!", "KEKW", "Incredible!", "So good!", "Best streamer!", "monkaW",
            "PogChamp", "5Head", "EZ Clap", "Let's goooo!"
        ]
        with open(CHATS_FILE, "w", encoding="utf-8") as f:
            for msg in default_messages:
                f.write(msg + "\n")
                
    if not os.path.exists(ID_FILE):
        default_id_messages = [
            "всем ку", "стрим огонь", "контент топчик", "вообще кайф", "так держать бро",
            "тащи дальше", "ахаха", "красиво", "опа занос", "годнота",
            "вот это момент", "кекв", "нереально просто", "как он это делает", "лучший стример",
            "щас выдаст", "давай максвин", "сюююдааа", "изи бабки", "погналиии"
        ]
        with open(ID_FILE, "w", encoding="utf-8") as f:
            for msg in default_id_messages:
                f.write(msg + "\n")
                
    if not os.path.exists(EMOTES_FILE):
        default_emotes = [
            "[emote:4860044:richrussiankids1eyes]",
            "[emote:4147900:catKISS]",
            "[emote:37225:KEKLEO]",
            "[emote:37226:KEKW]",
            "[emote:4148144:catblobDance]",
            "[emote:37245:peepoDJ]",
            "[emote:5756644:ratJAM]",
            "[emote:4147914:duckPls]",
            "[emote:4147884:vibePls]",
            "[emote:5756668:EZ]",
            "[emote:5756671:GIGACHAD]",
            "[emote:37218:Clap]",
            "[emote:4148074:HYPERCLAP]",
            "[emote:37233:PogU]",
            "[emote:37234:Prayge]",
            "[emote:5756504:NODDERS]",
            "[emote:3645849:TRUEING]",
            "[emote:4148081:Sadge]",
            "[emote:5273247:highCortisol]",
            "[emote:5882722:BANG]"
        ]
        with open(EMOTES_FILE, "w", encoding="utf-8") as f:
            for em in default_emotes:
                f.write(em + "\n")
    
    root = tk.Tk()
    app = ChatBotGUI(root)
    root.protocol("WM_DELETE_WINDOW", app.on_closing)
    root.mainloop()

if __name__ == "__main__":
    main()
