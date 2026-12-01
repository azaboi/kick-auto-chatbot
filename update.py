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

def load_accounts_db():
    """Akkauntlar bazasini yuklaydi."""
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
    """Chrome profilining Preferences faylidan Google emailini o'qiydi."""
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

def clean_cookie(cookie):
    """Cookie formatini Kick bilan to'liq moslashtiradi."""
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
        except Exception:
            pass
    if "expiry" in c:
        try:
            c["expiry"] = int(c["expiry"])
        except Exception:
            pass
    return c

def get_cookies_via_cdp(port=9222):
    """Chrome DevTools Protocol (CDP) orqali barcha cookielarni oladi."""
    try:
        version_url = f"http://127.0.0.1:{port}/json/version"
        r = requests.get(version_url, timeout=3)
        ws_url = r.json().get("webSocketDebuggerUrl")
    except Exception:
        ws_url = None

    if not ws_url:
        try:
            list_url = f"http://127.0.0.1:{port}/json/list"
            r = requests.get(list_url, timeout=3)
            tabs = r.json()
            if tabs:
                ws_url = tabs[0].get("webSocketDebuggerUrl")
        except Exception:
            pass

    if not ws_url:
        return []

    try:
        ws = websocket.create_connection(ws_url, timeout=5)
        msg_id = 1
        ws.send(json.dumps({"id": msg_id, "method": "Network.enable"}))
        ws.recv()

        msg_id += 1
        ws.send(json.dumps({"id": msg_id, "method": "Network.getAllCookies"}))
        resp = ws.recv()
        data = json.loads(resp)
        ws.close()

        if "result" in data and "cookies" in data["result"]:
            return data["result"]["cookies"]
    except Exception:
        pass

    return []

def get_all_existing_accounts():
    """Mavjud barcha akkauntlar ro'yxatini tartibli qaytaradi."""
    accounts_db = load_accounts_db()
    
    profiles = glob.glob(os.path.join(PROFILES_DIR, "acc*"))
    cookies = glob.glob(os.path.join(COOKIE_FOLDER, "acc*.json"))
    
    acc_map = {}
    
    for p in profiles:
        base = os.path.basename(p)
        m = re.search(r"acc(\d+)", base)
        if m:
            num = int(m.group(1))
            acc_map[num] = {"name": f"acc{num}", "profile": p, "cookie": None, "email": None}

    for c in cookies:
        base = os.path.basename(c)
        m = re.search(r"acc(\d+)\.json", base)
        if m:
            num = int(m.group(1))
            if num not in acc_map:
                acc_map[num] = {"name": f"acc{num}", "profile": None, "cookie": c, "email": None}
            else:
                acc_map[num]["cookie"] = c

    sorted_keys = sorted(acc_map.keys())
    result = []
    
    for num in sorted_keys:
        item = acc_map[num]
        acc_key = f"acc{num}"
        email = accounts_db.get(acc_key)
        if not email and item["profile"]:
            email = get_profile_google_email(item["profile"])
            if email:
                accounts_db[acc_key] = email
                save_accounts_db(accounts_db)
        item["email"] = email or "Google login qilinmagan"
        result.append(item)
        
    return result

def print_accounts_table(accounts):
    """Mavjud akkauntlarni chiroyli rangli jadval ko'rinishida ko'rsatadi."""
    print(f"\n{C}╔════════════════════════════════════════════════════════════════════════════════════╗{RESET}")
    print(f"{C}║{W}                     MAVJUD AKKAUNTLAR RO'YXATI                                     {C}║{RESET}")
    print(f"{C}╠══════╦════════════╦══════════════════════════════════╦════════════════╦════════════╣{RESET}")
    print(f"{C}║{W}  #   {C}║{W} Akkaunt    {C}║{W} Ulangan Google Email             {C}║{W} Cookie Holati   {C}║{W} Profil     {C}║{RESET}")
    print(f"{C}╠══════╬════════════╬══════════════════════════════════╬════════════════╬════════════╣{RESET}")
    
    for idx, acc in enumerate(accounts, 1):
        num_str = f"#{idx:02d}"
        name_str = acc["name"]
        email_str = acc["email"]
        if len(email_str) > 30:
            email_str = email_str[:27] + "..."
            
        cookie_path = acc["cookie"]
        if cookie_path and os.path.exists(cookie_path):
            try:
                with open(cookie_path, "r", encoding="utf-8") as f:
                    c_count = len(json.load(f))
                cookie_status = f"{G}{c_count} ta cookie{RESET}"
            except Exception:
                cookie_status = f"{Y}Mavjud (Buzuq){RESET}"
        else:
            cookie_status = f"{R}Cookie yo'q{RESET}"
            
        prof_status = f"{G}Mavjud{RESET}" if acc["profile"] and os.path.exists(acc["profile"]) else f"{R}Yo'q{RESET}"
        
        # Rangli qator chiqarish
        print(f"{C}║{Y} {num_str:<4} {C}║{W} {name_str:<10} {C}║{C} {email_str:<32} {C}║ {cookie_status:<22} {C}║ {prof_status:<18} {C}║{RESET}")
        
    print(f"{C}╚══════╩════════════╩══════════════════════════════════╩════════════════╩════════════╝{RESET}")

def update_single_account(acc_info):
    """
    Bitta akkauntni ochadi, foydalanuvchi Kick ga Google orqali qayta kirgach, yangi cookieni saqlaydi.
    """
    acc_name = acc_info["name"]
    email = acc_info["email"]
    
    profile_dir = os.path.abspath(os.path.join(PROFILES_DIR, acc_name))
    cookie_path = os.path.abspath(os.path.join(COOKIE_FOLDER, f"{acc_name}.json"))
    
    os.makedirs(profile_dir, exist_ok=True)
    os.makedirs(COOKIE_FOLDER, exist_ok=True)
    
    fix_profile_window_placement(profile_dir)
    
    print(f"\n{C}╔════════════════════════════════════════════════════════════════════════════════════╗{RESET}")
    print(f"{C}║{W}   [{acc_name.upper()}] COOKIE'LARINI YANGILASH (UPDATE / RE-LOGIN)                       {C}║{RESET}")
    print(f"{C}╚════════════════════════════════════════════════════════════════════════════════════╝{RESET}")
    print(f"  {Y}📧 Akkaunt Emaili:   {RESET}{W}{email}{RESET}")
    print(f"  {Y}📁 Chrome Profili:   {RESET}{W}{profile_dir}{RESET}")
    print(f"  {Y}🍪 Yangilanuvchi fayl: {RESET}{W}{cookie_path}{RESET}")
    print(f"{C}────────────────────────────────────────────────────────────────────────────────────{RESET}")

    if is_chrome_running():
        close_running_chrome()

    chrome_exe = find_chrome_executable()

    print(f"{DIM}Chrome brauzeri markazda ochilmoqda, iltimos kuting...{RESET}")

    # Markazda katta ochish koordinatalari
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

    chrome_cmd = [
        chrome_exe,
        f"--remote-debugging-port={DEBUG_PORT}",
        f"--user-data-dir={profile_dir}",
        "--hide-crash-restore-bubble",
        "--no-first-run",
        "--no-default-browser-check",
        f"--window-size={win_w},{win_h}",
        f"--window-position={pos_x},{pos_y}",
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

    print(f"\n{G}┌──────────────────────────────────────────────────────────────────────────────────┐{RESET}")
    print(f"{G}│{W}              >>> [{acc_name}] CHROME OCHILDI! ({email}) <<<                {G}│{RESET}")
    print(f"{G}└──────────────────────────────────────────────────────────────────────────────────┘{RESET}")
    print(f"  {C}1-QADAM:{RESET} {W}Kick.com sahifasida yuqori o'ng burchakdagi 'Log In' tugmasini bosing.{RESET}")
    print(f"  {C}2-QADAM:{RESET} {W}'Continue with Google' ni tanlang (profilingizda {Y}{email}{W} allaqachon tayyor).{RESET}")
    print(f"  {C}3-QADAM:{RESET} {W}Kick profilingizga to'liq kirgach, terminalga qaytib {G}ENTER{W} bosing!{RESET}")
    print(f"{G}──────────────────────────────────────────────────────────────────────────────────{RESET}")

    success = False
    while True:
        choice = input(f"\n{Y}👉 [{acc_name} ga kirib bo'lgach, yangi cookielarni saqlash uchun ENTER bosing (Bekor qilish=q)]: {RESET}").strip()
        if choice.lower() == "q":
            print(f"{Y}[Bekor qilindi] Ushbu akkaunt o'zgarishsiz qoldi.{RESET}")
            break

        print(f"\n{C}[OK] ENTER bosildi. Yangi Kick cookie'lari tekshirilmoqda...{RESET}")
        all_cookies = get_cookies_via_cdp(DEBUG_PORT)
        kick_cookies = [c for c in all_cookies if "kick.com" in c.get("domain", "")]
        saved_cookies = kick_cookies if kick_cookies else all_cookies

        if saved_cookies and len(saved_cookies) >= 5:
            cleaned_cookies = [clean_cookie(c) for c in saved_cookies]
            with open(cookie_path, "w", encoding="utf-8") as f:
                json.dump(cleaned_cookies, f, indent=2, ensure_ascii=False)

            # Yangi Google email o'zgargan bo'lsa yangilaymiz
            detected_email = get_profile_google_email(profile_dir)
            accounts_db = load_accounts_db()
            if detected_email:
                accounts_db[acc_name] = detected_email
                save_accounts_db(accounts_db)

            print(f"\n{G}╔════════════════════════════════════════════════════════════════════════════════════╗{RESET}")
            print(f"{G}║{W}       SUCCESS: {acc_name} cookie fayli muvaffaqiyatli YANGILANDI!                     {G}║{RESET}")
            print(f"{G}╠════════════════════════════════════════════════════════════════════════════════════╣{RESET}")
            print(f"{G}║{RESET}  Akkaunt:        {W}{acc_name:<45}{RESET}       {G}║{RESET}")
            print(f"{G}║{RESET}  Google Email:   {Y}{email:<45}{RESET}       {G}║{RESET}")
            print(f"{G}║{RESET}  Yangi cookie:   {C}{f'{len(cleaned_cookies)} ta yangi cookie saqlandi':<45}{RESET}       {G}║{RESET}")
            print(f"{G}║{RESET}  Fayl yo'li:     {W}{cookie_path:<45}{RESET}       {G}║{RESET}")
            print(f"{G}║{RESET}  Holat:          {G}{'Kick.com faol va ishga tayyor!':<45}{RESET}       {G}║{RESET}")
            print(f"{G}╚════════════════════════════════════════════════════════════════════════════════════╝{RESET}")
            success = True
            break
        else:
            print(f"\n{R}[!] Yetarli cookie topilmadi ({len(saved_cookies)} ta). Kick.com ga muvaffaqiyatli kirganingizga ishonch hosil qiling va qayta ENTER bosing.{RESET}")

    if chrome_proc:
        try:
            chrome_proc.terminate()
        except Exception:
            pass
    time.sleep(1)
    return success

def main():
    while True:
        os.system("cls" if os.name == "nt" else "clear")
        print(f"{C}======================================================================================{RESET}")
        print(f"{C}           ⚡ KICK.COM AKKAUNT COOKIE'LARINI YANGILASH DASTURI (UPDATE)               {RESET}")
        print(f"{C}======================================================================================{RESET}")
        print(f" {W}Bu dastur eskirgan yoki log out bo'lib qolgan akkauntlarni qayta kiritib,               {RESET}")
        print(f" {W}yangi cookie faylini yangilab beradi.{RESET}")
        
        accounts = get_all_existing_accounts()
        if not accounts:
            print(f"\n{R}[!] Hech qanday akkaunt topilmadi! Avval 'python login.py' orqali akkaunt qo'shing.{RESET}")
            input(f"\n{Y}Chiqish uchun ENTER bosing...{RESET}")
            break

        print_accounts_table(accounts)

        print(f"\n{M}Qaysi akkauntni yangilamoqchisiz?{RESET}")
        print(f"  {W}• Akkaunt raqamini kiriting (masalan: {G}1{W} yoki {G}3{W}){RESET}")
        print(f"  {W}• Yoki akkaunt nomini kiriting (masalan: {G}acc1{W}){RESET}")
        print(f"  {W}• Yoki emailning bir qismini kiriting (masalan: {G}termux{W}){RESET}")
        print(f"  {W}• {Y}0{W} - Barcha akkauntlarni navbatma-navbat yangilash{RESET}")
        print(f"  {W}• {R}q{W} - Chiqish{RESET}")
        
        ans = input(f"\n{Y}Tanlovingiz: {RESET}").strip()
        if not ans or ans.lower() == "q":
            print(f"\n{G}Dastur yakunlandi. Xayr!{RESET}")
            break

        # Hammasini ketma-ket yangilash
        if ans == "0":
            print(f"\n{Y}Barcha {len(accounts)} ta akkaunt navbatma-navbat yangilanadi!{RESET}")
            for acc in accounts:
                update_single_account(acc)
            print(f"\n{G}Barcha tanlangan akkauntlar tekshirildi!{RESET}")
            input(f"\n{Y}Davom etish uchun ENTER bosing...{RESET}")
            continue

        # Alohida akkauntni topish
        selected_acc = None
        
        # 1. Raqam bo'yicha (#1, 1, 2...)
        if ans.isdigit():
            idx = int(ans)
            if 1 <= idx <= len(accounts):
                selected_acc = accounts[idx - 1]

        # 2. acc nomi bo'yicha (acc1, acc2...)
        if not selected_acc:
            for acc in accounts:
                if acc["name"].lower() == ans.lower():
                    selected_acc = acc
                    break

        # 3. Email bo'yicha qidirish
        if not selected_acc:
            for acc in accounts:
                if ans.lower() in acc["email"].lower():
                    selected_acc = acc
                    break

        if not selected_acc:
            print(f"\n{R}[Xatolik] '{ans}' bo'yicha hech qanday akkaunt topilmadi!{RESET}")
            time.sleep(2)
            continue

        # Akkauntni yangilash
        update_single_account(selected_acc)
        
        again = input(f"\n{Y}Yana boshqa akkauntni yangilashni xohlaysizmi? (h/y, default: ha): {RESET}").strip().lower()
        if again in ["y", "yo'q", "no", "n"]:
            print(f"\n{G}Dastur yakunlandi. Endi 'python kick-chat.py' orqali chat botni ishga tushirishingiz mumkin!{RESET}")
            break

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n\n{Y}Jarayon foydalanuvchi tomonidan to'xtatildi.{RESET}")
    finally:
        if is_chrome_running():
            close_running_chrome()
