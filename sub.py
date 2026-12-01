import os
import sys
import json
import time
import glob
import re
import subprocess
import requests
import websocket
import colorama
from colorama import Fore, Style

colorama.init(autoreset=True)

# Ranglar
G = Fore.GREEN + Style.BRIGHT
C = Fore.CYAN + Style.BRIGHT
Y = Fore.YELLOW + Style.BRIGHT
R = Fore.RED + Style.BRIGHT
M = Fore.MAGENTA + Style.BRIGHT
W = Fore.WHITE + Style.BRIGHT
DIM = Style.DIM
RESET = Style.RESET_ALL

COOKIE_FOLDER = "cookies"
PROFILES_DIR = "chrome_profiles"
ACCOUNTS_DB = "accounts_list.json"
DEBUG_PORT = 9222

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

def is_chrome_running():
    """Tizimda Chrome jarayoni ishlayotganini tekshiradi."""
    try:
        output = subprocess.check_output(
            'tasklist /FI "IMAGENAME eq chrome.exe" /NH',
            shell=True,
            text=True,
            stderr=subprocess.DEVNULL
        )
        return "chrome.exe" in output.lower()
    except Exception:
        return False

def close_running_chrome():
    """Ochiq Chrome jarayonlarini to'liq yopadi."""
    try:
        subprocess.run(
            'taskkill /F /IM chrome.exe /T',
            shell=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        time.sleep(1.5)
        return True
    except Exception:
        return False

def fix_profile_window_placement(profile_dir):
    """Eski chekka koordinatalarni tozalab, markazda ochilishini ta'minlaydi."""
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

def extract_channel_slug(input_str):
    """Kanal nomi yoki to'liq URL dan toza kanal nomini ajratib oladi."""
    s = input_str.strip()
    s = re.sub(r"^https?://", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^www\.", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^kick\.com/", "", s, flags=re.IGNORECASE)
    s = s.split("?")[0].split("#")[0].strip("/")
    return s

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

def load_accounts_db():
    if os.path.exists(ACCOUNTS_DB):
        try:
            with open(ACCOUNTS_DB, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def follow_channel_cdp(port, channel_slug, session_name):
    """
    CDP orqali Kick sahifasiga ulanib, Follow (Отслеживать / Подписаться) tugmasini bosadi.
    Cloudflare chiqsa foydalanuvchiga yechish uchun vaqt beradi va sahifa to'liq yuklanguncha kutadi!
    """
    result = {
        "followed": False,
        "already_following": False,
        "rules_accepted": False,
        "message": ""
    }

    try:
        # WebSocket ulanishini topish
        ws = None
        for _ in range(12):
            try:
                tabs = requests.get(f"http://127.0.0.1:{port}/json", timeout=3).json()
                page_tabs = [t for t in tabs if t.get('type') == 'page' and 'kick.com' in t.get('url', '')]
                target_tab = page_tabs[0] if page_tabs else tabs[0]
                ws = websocket.create_connection(target_tab['webSocketDebuggerUrl'], timeout=5)
                break
            except Exception:
                time.sleep(1)

        if not ws:
            result["message"] = "WebSocket portiga ulanib bo'lmadi"
            print(f"  {C}[{session_name}]{RESET} {R}❌ Brauzer sahifasiga ulanib bo'lmadi.{RESET}")
            return result

        cf_notified = False
        action_done = False
        max_wait_seconds = 75  # Cloudflare yoki sahifa yuklanishi uchun 75 soniyagacha sabr bilan kutadi

        # Har bir urinishda butun sahifani skanerlovchi universal JS
        scan_and_act_js = """
        (() => {
            let title = (document.title || '').toLowerCase();
            let body = (document.body ? document.body.innerText || '' : '').toLowerCase();

            // 1. Cloudflare bormi?
            if (title.includes('just a moment') || body.includes('checking your browser') || body.includes('cloudflare')) {
                return { status: 'cloudflare' };
            }

            // 2. Unfollow (bekor qilish) modali ochiq turgan bo'lsa
            let cancelBtn = Array.from(document.querySelectorAll('button')).find(b => {
                let t = (b.innerText || '').toLowerCase().trim();
                return t === 'отмена' || t === 'cancel' || t === 'нет';
            });
            if (body.includes('прекратить отслеживание') || body.includes('перестать отслеживать') || body.includes('unfollow') || body.includes('отписаться')) {
                if (cancelBtn) cancelBtn.click();
                return { status: 'already_following', text: 'Unfollow modal yopildi (obuna saqlandi)' };
            }

            // 3. Allaqachon obuna bo'linganmi? (Following / Отслеживается / Вы подписаны)
            let followingBtn = document.querySelector('button[data-testid="following-button"]');
            if (followingBtn) {
                return { status: 'already_following', text: followingBtn.innerText.trim() };
            }

            let allBtns = Array.from(document.querySelectorAll('button'));
            let alreadyBtn = allBtns.find(b => {
                let t = (b.innerText || '').toLowerCase().trim();
                return t === 'following' || t === 'отслеживается' || t === 'вы отслеживаете' || 
                       t === 'вы подписаны' || t === 'подписка оформлена' ||
                       t.includes('отслеживается') || t.includes('вы отслеживаете') || t.includes('вы подписаны');
            });
            if (alreadyBtn) {
                return { status: 'already_following', text: alreadyBtn.innerText.trim() };
            }

            // 4. Follow tugmasi (Follow / Отслеживать / Подписаться)
            let followBtn = document.querySelector('button[data-testid="follow-button"]');
            if (followBtn) {
                followBtn.click();
                return { status: 'clicked', text: followBtn.innerText.trim() };
            }

            let targetBtn = allBtns.find(b => {
                let t = (b.innerText || '').toLowerCase().trim();
                return t === 'follow' || t === 'отслеживать' || t === 'подписаться' || t === 'kuzatish' ||
                       (t.includes('подписаться') && !t.includes('отписаться') && !t.includes('вы подписаны')) ||
                       (t.includes('отслеживать') && !t.includes('вы отслеживаете') && !t.includes('прекратить')) ||
                       (t.includes('follow') && !t.includes('following') && !t.includes('unfollow'));
            });

            if (targetBtn) {
                targetBtn.click();
                return { status: 'clicked', text: targetBtn.innerText.trim() };
            }

            // Hali sahifa yuklanmoqda
            return { status: 'loading' };
        })()
        """

        start_time = time.time()
        while time.time() - start_time < max_wait_seconds:
            try:
                ws.send(json.dumps({'id': 100, 'method': 'Runtime.evaluate', 'params': {'expression': scan_and_act_js, 'returnByValue': True}}))
                resp = json.loads(ws.recv())
                val = resp.get('result', {}).get('result', {}).get('value', {})
                status = val.get('status', 'loading')
                text = val.get('text', '')

                if status == 'cloudflare':
                    if not cf_notified:
                        print(f"  {C}[{session_name}]{RESET} {Y}⚠️  Cloudflare tekshiruvi! Iltimos ekrandagi brauzerda tasdiqlang (Kutilmoqda...){RESET}")
                        cf_notified = True
                    time.sleep(2)
                    continue

                if status == 'already_following':
                    result["already_following"] = True
                    result["message"] = f"Allaqachon obuna bo'lingan ({text})"
                    print(f"  {C}[{session_name}]{RESET} {Y}ℹ️  Ushbu akkaunt allaqachon kanalga obuna bo'lgan ({text}){RESET}")
                    action_done = True
                    break

                if status == 'clicked':
                    # Tugma bosildi! 2 soniya kutib, modallar chiqmaganini tekshiramiz
                    time.sleep(2)
                    cancel_check_js = """
                    (() => {
                        let cancelBtn = Array.from(document.querySelectorAll('button')).find(b => {
                            let t = (b.innerText || '').toLowerCase().trim();
                            return t === 'отмена' || t === 'cancel' || t === 'нет';
                        });
                        let body = (document.body ? document.body.innerText || '' : '').toLowerCase();
                        if (body.includes('прекратить отслеживание') || body.includes('unfollow') || body.includes('отписаться')) {
                            if (cancelBtn) cancelBtn.click();
                            return { cancelled: true };
                        }
                        return { cancelled: false };
                    })()
                    """
                    ws.send(json.dumps({'id': 101, 'method': 'Runtime.evaluate', 'params': {'expression': cancel_check_js, 'returnByValue': True}}))
                    c_resp = json.loads(ws.recv()).get('result', {}).get('result', {}).get('value', {})
                    
                    if c_resp.get('cancelled'):
                        result["already_following"] = True
                        result["message"] = "Allaqachon obuna bo'lingan ekan (Bekor qilish oynasi yopildi)"
                        print(f"  {C}[{session_name}]{RESET} {Y}ℹ️  Allaqachon obuna bo'lingan ekan (Bekor qilish modali yopildi, obuna saqlandi){RESET}")
                    else:
                        result["followed"] = True
                        btn_name = text if text else "Подписаться"
                        result["message"] = f"Kanalga obuna bo'lindi ({btn_name})"
                        print(f"  {C}[{session_name}]{RESET} {G}✅ Kanalga muvaffaqiyatli obuna bo'lindi ({btn_name})!{RESET}")
                    
                    action_done = True
                    break

                # Agar hali loading bo'lsa
                time.sleep(1.5)

            except Exception:
                time.sleep(1.5)

        if not action_done:
            result["message"] = "Follow / Подписаться tugmasi topilmadi (Vaqt tugadi)"
            print(f"  {C}[{session_name}]{RESET} {R}⚠️  Follow tugmasi topilmadi (Sahifa ochilmadi yoki vaqt tugadi){RESET}")

        # Chat qoidalari chiqsa tasdiqlash
        try:
            rules_js = """
            (() => {
                let allBtns = Array.from(document.querySelectorAll('button'));
                let ruleBtn = allBtns.find(b => {
                    let t = (b.innerText || '').toLowerCase().trim();
                    return ['accept', 'agree', 'got it', 'принять', 'понятно', 'согласен'].some(w => t.includes(w));
                });
                if (ruleBtn) {
                    ruleBtn.click();
                    return { success: true };
                }
                return { success: false };
            })()
            """
            ws.send(json.dumps({'id': 102, 'method': 'Runtime.evaluate', 'params': {'expression': rules_js, 'returnByValue': True}}))
            ws.recv()
        except Exception:
            pass

        ws.close()

    except Exception as e:
        result["message"] = f"Xatolik: {e}"
        print(f"  {C}[{session_name}]{RESET} {R}❌ Xatolik yuz berdi: {e}{RESET}")

    return result

def run_sub_for_account(acc_name, channel_slug, email=""):
    """Bitta akkaunt bilan kanalga follow/join qiladi."""
    email_info = f" ({email})" if email else ""
    print(f"\n{C}▶ [{acc_name}]{RESET}{W}{email_info} kanalga ulanmoqda...{RESET}")

    if is_chrome_running():
        close_running_chrome()

    chrome_exe = find_chrome_executable()
    profile_dir = os.path.abspath(os.path.join(PROFILES_DIR, acc_name))
    os.makedirs(profile_dir, exist_ok=True)
    
    # Ekranning markazida katta oyna qilib ochish
    fix_profile_window_placement(profile_dir)
    screen_w, screen_h = 1920, 1080
    try:
        import ctypes
        screen_w = ctypes.windll.user32.GetSystemMetrics(0)
        screen_h = ctypes.windll.user32.GetSystemMetrics(1)
    except Exception:
        pass
    win_w, win_h = 1200, 800
    pos_x = max(20, (screen_w - win_w) // 2)
    pos_y = max(20, (screen_h - win_h) // 2)

    user_data_arg = f"--user-data-dir={profile_dir}"
    target_url = f"https://kick.com/{channel_slug}"

    chrome_cmd = [
        chrome_exe,
        f"--remote-debugging-port={DEBUG_PORT}",
        user_data_arg,
        "--hide-crash-restore-bubble",
        "--no-first-run",
        "--no-default-browser-check",
        f"--window-size={win_w},{win_h}",
        f"--window-position={pos_x},{pos_y}",
        target_url
    ]

    chrome_proc = subprocess.Popen(chrome_cmd)

    port_ready = False
    for _ in range(15):
        time.sleep(1)
        try:
            r = requests.get(f"http://127.0.0.1:{DEBUG_PORT}/json/version", timeout=1)
            if r.status_code == 200:
                port_ready = True
                break
        except Exception:
            pass

    if not port_ready:
        print(f"  {C}[{acc_name}]{RESET} {R}❌ Chrome portiga ulanib bo'lmadi.{RESET}")
        if chrome_proc:
            chrome_proc.terminate()
        return {"followed": False, "already_following": False, "message": "Port ochilmadi"}

    # Cookie'larni kerak bo'lsa yangilash
    cookie_path = os.path.join(COOKIE_FOLDER, f"{acc_name}.json")
    if os.path.exists(cookie_path):
        try:
            with open(cookie_path, "r", encoding="utf-8") as f:
                saved_cookies = json.load(f)
            tabs = requests.get(f"http://127.0.0.1:{DEBUG_PORT}/json", timeout=2).json()
            page_tabs = [t for t in tabs if t.get('type') == 'page' and 'kick.com' in t.get('url', '')]
            ws_url = page_tabs[0]['webSocketDebuggerUrl'] if page_tabs else tabs[0]['webSocketDebuggerUrl']
            ws = websocket.create_connection(ws_url, timeout=3)
            for raw_c in saved_cookies:
                c = clean_cookie(raw_c)
                param = {
                    "name": c["name"],
                    "value": c["value"],
                    "domain": c.get("domain", ".kick.com"),
                    "path": c.get("path", "/")
                }
                ws.send(json.dumps({"id": 5, "method": "Network.setCookie", "params": param}))
            ws.close()
        except Exception:
            pass

    # Sahifa yuklanishi va obuna bo'lishni kutish
    res = follow_channel_cdp(DEBUG_PORT, channel_slug, acc_name)
    time.sleep(1.5)

    if chrome_proc:
        try:
            chrome_proc.terminate()
        except Exception:
            pass
    time.sleep(1)
    return res

def main():
    print(f"\n{C}╔══════════════════════════════════════════════════════════════════╗{RESET}")
    print(f"{C}║{W}           KICK.COM KANALGA A'ZO BO'LISH (FOLLOW / JOIN)          {C}║{RESET}")
    print(f"{C}╚══════════════════════════════════════════════════════════════════╝{RESET}\n")

    # 1. Kanal nomini olish
    if len(sys.argv) > 1:
        raw_channel = sys.argv[1]
    else:
        raw_channel = input(f"{Y}👉 Kanal nomini yoki havolasini kiriting (masalan: ZLOYn yoki xqc): {RESET}").strip()

    channel_slug = extract_channel_slug(raw_channel)
    if not channel_slug:
        print(f"{R}[XATOLIK] Kanal nomi kiritilmadi! Dastur to'xtatildi.{RESET}")
        sys.exit(1)

    print(f"\n{G}🎯 Maqsadli kanal:{RESET} {W}https://kick.com/{channel_slug}{RESET}")

    # 2. Mavjud akkauntlarni topish
    cookie_files = sorted(
        glob.glob(os.path.join(COOKIE_FOLDER, "acc*.json")),
        key=lambda x: [int(c) if c.isdigit() else c for c in re.split(r'(\d+)', x)]
    )

    if not cookie_files:
        print(f"{R}[XATOLIK] '{COOKIE_FOLDER}' papkasida hech qanday akkaunt topilmadi!{RESET}")
        print(f"{Y}Avval 'python login.py' orqali bot akkauntlarini qo'shing.{RESET}")
        sys.exit(1)

    accounts_db = load_accounts_db()

    print(f"\n{C}Topilgan akkauntlar ({len(cookie_files)} ta):{RESET}")
    for idx, cf in enumerate(cookie_files, 1):
        name = os.path.basename(cf).replace(".json", "")
        email = accounts_db.get(name, "Kiritilmagan")
        print(f"  {Y}{idx:02d}.{RESET} {W}{name:<8}{RESET} {DIM}— {email}{RESET}")

    # 3. Akkauntlarni tanlash
    print(f"\n{M}Qaysi akkauntlar orqali kanalga qo'shilmoqchisiz?{RESET}")
    print(f"  {G}0.{RESET} {W}Barcha akkauntlar orqali (Barchasi navbatma-navbat){RESET}")
    print(f"  {DIM}Yoki alohida raqamni kiriting (masalan: 1 yoki 1,2,3){RESET}")
    choice = input(f"{Y}Tanlovingiz [0=Barchasi]: {RESET}").strip()

    target_cookies = []
    if not choice or choice == "0":
        target_cookies = cookie_files
    else:
        parts = [p.strip() for p in choice.split(",") if p.strip()]
        for p in parts:
            if p.isdigit():
                i = int(p)
                if 1 <= i <= len(cookie_files):
                    target_cookies.append(cookie_files[i - 1])
            else:
                for cf in cookie_files:
                    if p.lower() in os.path.basename(cf).lower():
                        target_cookies.append(cf)
                        break

    if not target_cookies:
        target_cookies = cookie_files

    print(f"\n{C}============================================================{RESET}")
    print(f"{G}Jarayon boshlanmoqda: {len(target_cookies)} ta akkaunt bilan https://kick.com/{channel_slug}{RESET}")
    print(f"{DIM}Ekranda ochilgan brauzerda Cloudflare chiqsa, bemalol tasdiqlang — bot sabr bilan kutadi!{RESET}")
    print(f"{C}============================================================{RESET}")

    results_summary = {
        "total": len(target_cookies),
        "followed": 0,
        "already": 0,
        "failed": 0
    }

    for cf in target_cookies:
        acc_name = os.path.basename(cf).replace(".json", "")
        email = accounts_db.get(acc_name, "")
        
        res = run_sub_for_account(acc_name, channel_slug, email)
        
        if res.get("followed"):
            results_summary["followed"] += 1
        elif res.get("already_following"):
            results_summary["already"] += 1
        else:
            results_summary["failed"] += 1

        time.sleep(2)

    # Yakuniy statistika
    print(f"\n{C}============================================================{RESET}")
    print(f"{W}                   XULOSA / NATIJALAR                       {RESET}")
    print(f"{C}============================================================{RESET}")
    print(f"  {W}Jami akkauntlar:       {C}{results_summary['total']} ta{RESET}")
    print(f"  {W}Yangi obuna bo'lgan:   {G}{results_summary['followed']} ta{RESET}")
    print(f"  {W}Allaqachon obuna:      {Y}{results_summary['already']} ta{RESET}")
    print(f"  {W}Xatolik / Boshqa:      {R}{results_summary['failed']} ta{RESET}")
    print(f"{C}============================================================{RESET}")
    print(f"\n{G}Tayyor! Endi 'python kick-chat.py' orqali chat botni ishga tushirishingiz mumkin!{RESET}\n")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n\n{Y}Jarayon to'xtatildi.{RESET}")
    finally:
        if is_chrome_running():
            close_running_chrome()
