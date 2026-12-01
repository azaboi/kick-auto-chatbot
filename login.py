import os
import sys
import json
import time
import glob
import re
import shutil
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
EMAILS_FILE = "google_emails.txt"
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

def load_accounts_db():
    """Saqlangan akkauntlar va ularning Google emaillari bazasini yuklaydi."""
    if os.path.exists(ACCOUNTS_DB):
        try:
            with open(ACCOUNTS_DB, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_accounts_db(db):
    """Akkauntlar bazasini saqlaydi."""
    with open(ACCOUNTS_DB, "w", encoding="utf-8") as f:
        json.dump(db, f, indent=2, ensure_ascii=False)

def get_profile_google_email(profile_dir):
    """Chrome profilining Preferences faylidan ulangan Google emailini avtomatik o'qiydi."""
    prefs_path = os.path.join(profile_dir, "Default", "Preferences")
    if not os.path.exists(prefs_path):
        return None
    try:
        with open(prefs_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        acc_info = data.get("account_info", [])
        if acc_info and isinstance(acc_info, list) and len(acc_info) > 0:
            return acc_info[-1].get("email", "").strip().lower()
    except Exception:
        pass
    return None

def get_next_account_number():
    """Keyingi navbatdagi akkaunt raqamini aniqlaydi (acc1, acc2, acc3...)."""
    os.makedirs(COOKIE_FOLDER, exist_ok=True)
    os.makedirs(PROFILES_DIR, exist_ok=True)

    existing_cookies = glob.glob(os.path.join(COOKIE_FOLDER, "acc*.json"))
    existing_profiles = glob.glob(os.path.join(PROFILES_DIR, "acc*"))

    max_idx = 0
    for f in existing_cookies:
        basename = os.path.basename(f)
        match = re.match(r"^acc(\d+)\.json$", basename, re.IGNORECASE)
        if match:
            idx = int(match.group(1))
            if idx > max_idx:
                max_idx = idx

    for p in existing_profiles:
        basename = os.path.basename(p)
        match = re.match(r"^acc(\d+)$", basename, re.IGNORECASE)
        if match:
            idx = int(match.group(1))
            if idx > max_idx:
                max_idx = idx

    return max_idx + 1

def clean_cookie(cookie):
    """Cookie formatini Kick bot bilan moslashtiradi."""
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

def get_cookies_via_cdp(port=DEBUG_PORT):
    """Chrome DevTools Protocol (CDP) orqali barcha cookielarni to'g'ridan-to'g'ri oladi."""
    try:
        tabs_resp = requests.get(f"http://127.0.0.1:{port}/json", timeout=2)
        if tabs_resp.status_code != 200:
            return []
        tabs = tabs_resp.json()
        if not tabs:
            return []

        target_ws_url = None
        for t in tabs:
            if "kick.com" in t.get("url", "").lower():
                target_ws_url = t.get("webSocketDebuggerUrl")
                break
        if not target_ws_url and tabs:
            target_ws_url = tabs[0].get("webSocketDebuggerUrl")

        if not target_ws_url:
            return []

        ws = websocket.create_connection(target_ws_url, timeout=3)
        ws.send(json.dumps({"id": 1, "method": "Network.getAllCookies"}))
        raw_res = json.loads(ws.recv())
        ws.close()

        cookies = raw_res.get("result", {}).get("cookies", [])
        return cookies
    except Exception:
        return []

def get_predefined_emails():
    """Agar foydalanuvchi google_emails.txt ga 60 ta emailini yozgan bo'lsa, ularni o'qiydi."""
    if os.path.exists(EMAILS_FILE):
        try:
            with open(EMAILS_FILE, "r", encoding="utf-8") as f:
                lines = [line.strip().lower() for line in f if line.strip() and not line.startswith("#")]
                return lines
        except Exception:
            pass
    return []

def setup_account(acc_num):
    """
    Berilgan acc_num uchun mustaqil profil ochadi va Google email dublikatlarini tekshiradi.
    """
    os.makedirs(COOKIE_FOLDER, exist_ok=True)
    os.makedirs(PROFILES_DIR, exist_ok=True)

    profile_dir = os.path.abspath(os.path.join(PROFILES_DIR, f"acc{acc_num}"))
    save_cookie_path = os.path.join(COOKIE_FOLDER, f"acc{acc_num}.json")
    accounts_db = load_accounts_db()

    predefined_emails = get_predefined_emails()
    used_emails = set(accounts_db.values())
    unused_emails = [e for e in predefined_emails if e not in used_emails]

    print(f"\n{C}╔══════════════════════════════════════════════════════════════════╗{RESET}")
    print(f"{C}║{W}   [AKKAUNT #{acc_num}] MUSTAQIL CHROME PROFILI VA GOOGLE SIGN IN        {C}║{RESET}")
    print(f"{C}╚══════════════════════════════════════════════════════════════════╝{RESET}")
    print(f"  {Y}📁 Doimiy Chrome profili:{RESET} {W}{profile_dir}{RESET}")
    print(f"  {Y}🍪 Cookie JSON fayli:    {RESET} {W}{save_cookie_path}{RESET}")

    if predefined_emails:
        print(f"\n  {M}📋 'google_emails.txt': {len(used_emails)} / {len(predefined_emails)} ta email ulandi.{RESET}")
        if unused_emails:
            print(f"  {G}👉 Navbatdagi tavsiya etilgan email: {W}{unused_emails[0]}{RESET}")
    print(f"{C}──────────────────────────────────────────────────────────────────{RESET}")

    if is_chrome_running():
        close_running_chrome()

    chrome_exe = find_chrome_executable()
    os.makedirs(profile_dir, exist_ok=True)

    print(f"{DIM}Chrome brauzeri ochilmoqda, iltimos kuting...{RESET}")

    chrome_cmd = [
        chrome_exe,
        f"--remote-debugging-port={DEBUG_PORT}",
        f"--user-data-dir={profile_dir}",
        "--hide-crash-restore-bubble",
        "--no-first-run",
        "--no-default-browser-check",
        "https://accounts.google.com",
        "https://kick.com"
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
        print(f"\n{R}[XATOLIK] Chrome portiga ulanib bo'lmadi.{RESET}")
        if chrome_proc:
            chrome_proc.terminate()
        return False

    print(f"\n{G}┌──────────────────────────────────────────────────────────────────┐{RESET}")
    print(f"{G}│{W}              >>> [AKKAUNT #{acc_num}] CHROME OCHILDI! <<<                 {G}│{RESET}")
    print(f"{G}└──────────────────────────────────────────────────────────────────┘{RESET}")
    print(f"  {C}1-QADAM:{RESET} {W}1-tabda (Google) o'z Google hisobingizga kiring (Sign in).{RESET}")
    print(f"  {C}2-QADAM:{RESET} {W}2-tabga (Kick.com) o'tib, 'Log In' -> 'Continue with Google' qiling.{RESET}")
    print(f"  {C}3-QADAM:{RESET} {W}Tizimga kirib bo'lgach, terminalda {G}ENTER{W} tugmasini bosing!{RESET}")
    print(f"  {DIM}★ Dastur dublikat email kiritilganini avtomatik nazorat qiladi.{RESET}")
    print(f"{G}──────────────────────────────────────────────────────────────────{RESET}")

    while True:
        input(f"\n{Y}👉 [Akkaunt #{acc_num} ga kirib bo'lgach, saqlash uchun ENTER bosing]: {RESET}")

        detected_email = get_profile_google_email(profile_dir)

        if detected_email:
            duplicate_found = False
            for existing_acc, existing_email in accounts_db.items():
                if existing_acc != f"acc{acc_num}" and existing_email.lower() == detected_email.lower():
                    print(f"\n{R}!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!{RESET}")
                    print(f"{R}⚠️  DIQQAT! XATOLIK - DUBLIKAT EMAIL ANIQLANDI!{RESET}")
                    print(f"{W}Ushbu Google email ({Y}{detected_email}{W}) allaqachon '{C}{existing_acc}{W}' da ishlatilgan!{RESET}")
                    print(f"{W}Siz adashib bitta Google akkauntni 2 marta kiritdingiz!{RESET}")
                    print(f"{Y}Iltimos, Chrome'da boshqa yangi Google akkauntingizga kiring va qayta ENTER bosing.{RESET}")
                    print(f"{R}!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!{RESET}")
                    duplicate_found = True
                    break

            if duplicate_found:
                continue

        print(f"\n{C}[OK] ENTER bosildi. Kick cookie'lari olinmoqda...{RESET}")
        all_cookies = get_cookies_via_cdp(DEBUG_PORT)
        kick_cookies = [c for c in all_cookies if "kick.com" in c.get("domain", "")]
        saved_cookies = kick_cookies if kick_cookies else all_cookies

        if saved_cookies:
            cleaned_cookies = [clean_cookie(c) for c in saved_cookies]
            with open(save_cookie_path, "w", encoding="utf-8") as f:
                json.dump(cleaned_cookies, f, indent=2, ensure_ascii=False)

            if detected_email:
                accounts_db[f"acc{acc_num}"] = detected_email
            else:
                accounts_db[f"acc{acc_num}"] = f"Akkaunt #{acc_num}"
            save_accounts_db(accounts_db)

            print(f"\n{G}╔══════════════════════════════════════════════════════════════════╗{RESET}")
            print(f"{G}║{W}          SUCCESS: Akkaunt #{acc_num} muvaffaqiyatli saqlandi!           {G}║{RESET}")
            print(f"{G}╠══════════════════════════════════════════════════════════════════╣{RESET}")
            if detected_email:
                print(f"{G}║{RESET}  Google Akkaunt: {Y}{detected_email:<38}{RESET}        {G}║{RESET}")
            print(f"{G}║{RESET}  Cookie fayli:   {W}{save_cookie_path:<38}{RESET}        {G}║{RESET}")
            print(f"{G}║{RESET}  Cookie soni:    {G}{len(cleaned_cookies)} ta to'liq cookie{RESET}                           {G}║{RESET}")
            print(f"{G}║{RESET}  Chrome profili: {C}{f'acc{acc_num} (Google login saqlanib qoldi)':<38}{RESET} {G}║{RESET}")
            print(f"{G}╚══════════════════════════════════════════════════════════════════╝{RESET}")
            res = True
            break
        else:
            print(f"\n{R}[!] Cookie olinmadi. Iltimos Kick.com ga kirganingizni tekshirib qayta ENTER bosing.{RESET}")

    if chrome_proc:
        try:
            chrome_proc.terminate()
        except Exception:
            pass
    time.sleep(1)
    return res

def list_existing_accounts():
    """Hozirgi saqlangan barcha akkauntlar, Google emaillari va holatini ko'rsatadi."""
    accounts_db = load_accounts_db()
    cookie_files = sorted(glob.glob(os.path.join(COOKIE_FOLDER, "acc*.json")),
                          key=lambda x: [int(c) if c.isdigit() else c for c in re.split(r'(\d+)', x)])
    profiles = sorted(glob.glob(os.path.join(PROFILES_DIR, "acc*")),
                      key=lambda x: [int(c) if c.isdigit() else c for c in re.split(r'(\d+)', x)])

    all_accs = set()
    for c in cookie_files:
        m = re.search(r"acc(\d+)\.json", c)
        if m:
            all_accs.add(int(m.group(1)))
    for p in profiles:
        m = re.search(r"acc(\d+)$", p)
        if m:
            all_accs.add(int(m.group(1)))

    print(f"\n{C}┌──────────────────────────────────────────────────────────────────┐{RESET}")
    print(f"{C}│{W}             MAVJUD BOT AKKAUNTLARI RO'YXATI                      {C}│{RESET}")
    print(f"{C}│{DIM}                 (Jami ulangan: {len(all_accs)} ta akkaunt)                     {C}│{RESET}")
    print(f"{C}└──────────────────────────────────────────────────────────────────┘{RESET}")
    if not all_accs:
        print(f"  {DIM}Hozircha hech qanday akkaunt saqlanmagan.{RESET}")
    else:
        for idx in sorted(all_accs):
            acc_key = f"acc{idx}"
            email = accounts_db.get(acc_key, "Noma'lum email")
            profile_exists = os.path.exists(os.path.join(PROFILES_DIR, acc_key))
            cookie_exists = os.path.exists(os.path.join(COOKIE_FOLDER, f"{acc_key}.json"))
            status = f"{G}[TAYYOR]{RESET}" if (profile_exists and cookie_exists) else f"{Y}[CHALA]{RESET}"
            print(f"  {C}• #{idx:02d} ({acc_key}):{RESET} {W}{email:<32}{RESET} {status}")

    predefined_emails = get_predefined_emails()
    if predefined_emails:
        used_count = len([e for e in predefined_emails if e in accounts_db.values()])
        print(f"\n  {M}📊 'google_emails.txt' bo'yicha: {used_count}/{len(predefined_emails)} ta email ulandi.{RESET}")
    print(f"{C}──────────────────────────────────────────────────────────────────{RESET}")

def reset_all_accounts():
    """Barcha saqlangan Chrome profillari va cookielarni birdaniga to'liq tozalaydi."""
    confirm = input(f"\n{R}⚠️  [DIQQAT] Barcha bot Chrome profillari va Cookie'larni tozalaysizmi? (Enter=Ha / yo'q): {RESET}").strip().lower()
    if confirm in ["", "h", "ha", "y", "yes", "1"]:
        print(f"{DIM}Tozalanmoqda...{RESET}")
        if is_chrome_running():
            close_running_chrome()

        if os.path.exists(COOKIE_FOLDER):
            shutil.rmtree(COOKIE_FOLDER, ignore_errors=True)
        os.makedirs(COOKIE_FOLDER, exist_ok=True)

        if os.path.exists(PROFILES_DIR):
            shutil.rmtree(PROFILES_DIR, ignore_errors=True)
        os.makedirs(PROFILES_DIR, exist_ok=True)

        if os.path.exists(ACCOUNTS_DB):
            try:
                os.remove(ACCOUNTS_DB)
            except Exception:
                pass

        print(f"\n{G}=================================================================={RESET}")
        print(f"{G} ✅ Barcha Chrome profillari va Cookie'lar to'liq tozalandi!{RESET}")
        print(f"{W} Endi 0 dan toza 'acc1' sifatida boshlashingiz mumkin.{RESET}")
        print(f"{G}=================================================================={RESET}")
    else:
        print(f"{Y}Tozalash bekor qilindi.{RESET}")

def main():
    os.makedirs(COOKIE_FOLDER, exist_ok=True)
    os.makedirs(PROFILES_DIR, exist_ok=True)

    print(f"\n{C}╔══════════════════════════════════════════════════════════════════╗{RESET}")
    print(f"{C}║{W}         KICK AUTO CHATBOT - MUSTAQIL CHROME PROFILLARI           {C}║{RESET}")
    print(f"{C}╚══════════════════════════════════════════════════════════════════╝{RESET}")

    while True:
        list_existing_accounts()
        next_num = get_next_account_number()

        print(f"\n{Y}Qanday amal bajarmoqchisiz?{RESET}")
        print(f"  {G}[1]{RESET}  {W}🌟 Yangi akkaunt qo'shish {C}(Akkaunt #{next_num} uchun Chrome ochish){RESET}")
        print(f"  {C}[2]{RESET}  {W}🔍 Mavjud akkaunt profilini qayta ochish / tekshirish{RESET}")
        print(f"  {R}[3]{RESET}  {W}🗑️  Barcha bot akkauntlarini 0 dan tozalash (Reset){RESET}")
        print(f"  {DIM}[0]  Chiqish{RESET}")

        choice = input(f"\n{Y}👉 Tanlovingiz [1-3, default=1 (Akkaunt #{next_num})]: {RESET}").strip()

        if choice in ["", "1"]:
            setup_account(next_num)
        elif choice == "2":
            acc_to_edit = input(f"{Y}👉 Qaysi akkaunt raqamini ochmoqchisiz? (masalan: 1 yoki 2): {RESET}").strip()
            try:
                edit_num = int(re.sub(r"\D", "", acc_to_edit))
                if edit_num > 0:
                    setup_account(edit_num)
            except ValueError:
                print(f"{R}Noto'g'ri raqam kiritildi.{RESET}")
        elif choice == "3":
            reset_all_accounts()
        elif choice in ["0", "exit", "q"]:
            print(f"\n{G}Dastur yakunlandi. Keyingi qadamlar:{RESET}")
            print(f" {C}1. Kanalga obuna (Follow/Join) qilish uchun:{RESET} {W}python sub.py{RESET}")
            print(f" {C}2. Chat botni ishga tushirish uchun:      {RESET} {W}python kick-chat.py{RESET}\n")
            break
        else:
            print(f"{R}Noto'g'ri tanlov.{RESET}")

if __name__ == "__main__":
    main()
