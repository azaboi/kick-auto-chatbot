import os
import sys
import glob
import json
import time
import subprocess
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
CHATS_FILE = "chats.txt"
ID_FILE = "id.txt"
EMOTES_FILE = "emotes.txt"

def get_stats():
    """Tizimdagi akkauntlar, cookielar va fayllar holatini qaytaradi."""
    accounts_count = 0
    if os.path.exists(ACCOUNTS_DB):
        try:
            with open(ACCOUNTS_DB, "r", encoding="utf-8") as f:
                accounts_count = len(json.load(f))
        except Exception:
            pass
    if accounts_count == 0 and os.path.exists(PROFILES_DIR):
        accounts_count = len(glob.glob(os.path.join(PROFILES_DIR, "acc*")))

    cookies_count = len(glob.glob(os.path.join(COOKIE_FOLDER, "acc*.json"))) if os.path.exists(COOKIE_FOLDER) else 0

    chats_count = 0
    if os.path.exists(CHATS_FILE):
        try:
            with open(CHATS_FILE, "r", encoding="utf-8") as f:
                chats_count = len([l for l in f if l.strip()])
        except Exception:
            pass

    id_count = 0
    if os.path.exists(ID_FILE):
        try:
            with open(ID_FILE, "r", encoding="utf-8") as f:
                id_count = len([l for l in f if l.strip()])
        except Exception:
            pass

    emotes_count = 0
    if os.path.exists(EMOTES_FILE):
        try:
            with open(EMOTES_FILE, "r", encoding="utf-8") as f:
                emotes_count = len([l for l in f if l.strip()])
        except Exception:
            pass

    return {
        "accounts": accounts_count,
        "cookies": cookies_count,
        "chats": chats_count,
        "id": id_count,
        "emotes": emotes_count
    }

def print_header(stats):
    """Bosh menyu sarlavhasi va statistikasi."""
    os.system("cls" if os.name == "nt" else "clear")
    print(f"{C}╔════════════════════════════════════════════════════════════════════════════════════╗{RESET}")
    print(f"{C}║{W}                 🚀 KICK.COM AUTO CHATBOT & MULTI-ACCOUNT MANAGER                   {C}║{RESET}")
    print(f"{C}╠════════════════════════════════════════════════════════════════════════════════════╣{RESET}")
    print(f"{C}║{RESET}  {Y}👥 Jami Akkauntlar:{RESET} {G}{stats['accounts']:<3} ta{RESET}  │  {Y}🍪 Cookie Fayllari:{RESET} {G}{stats['cookies']:<3} ta{RESET}  │  {Y}🎭 Live Emotes:{RESET} {G}{stats['emotes']:<3} ta{RESET}  {C}║{RESET}")
    print(f"{C}║{RESET}  {Y}📄 chats.txt:{RESET}       {G}{stats['chats']:<3} ta{RESET}  │  {Y}📑 id.txt:{RESET}          {G}{stats['id']:<3} ta{RESET}  │  {Y}🛡️ Rejim:{RESET}       {G}Anti-Captcha{RESET}   {C}║{RESET}")
    print(f"{C}╚════════════════════════════════════════════════════════════════════════════════════╝{RESET}")

def print_menu():
    """Asosiy menyu bo'limlari."""
    print(f"\n{W}Quyidagi funksiyalardan birini tanlang:{RESET}\n")
    print(f"  {G}[1]{W} 🔑 Login  {DIM}— Yangi akkaunt qo'shish va Google orqali tizimga kirish{RESET}")
    print(f"  {C}[2]{W} ➕ Sub    {DIM}— Kanalga obuna bo'lish / Follow (Barcha akkauntlar bilan){RESET}")
    print(f"  {M}[3]{W} 💬 Koment {DIM}— Parallel Chat Botni ishga tushirish (kick-chat.py GUI){RESET}")
    print(f"  {Y}[4]{W} 🔄 Update {DIM}— Eskirgan yoki log out bo'lgan cookielarni yangilash{RESET}")
    print(f"  {W}[5] 📋 Ro'yxat {DIM}— Mavjud barcha akkauntlar va emaillar jadvalini ko'rish{RESET}")
    print(f"  {R}[0]{W} 🚪 Chiqish{RESET}")
    print(f"{C}────────────────────────────────────────────────────────────────────────────────────{RESET}")

def run_script(script_name):
    """Tanlangan skriptni to'liq mustaqil terminalda ishga tushiradi."""
    if not os.path.exists(script_name):
        print(f"\n{R}[XATOLIK] '{script_name}' fayli topilmadi!{RESET}")
        time.sleep(2)
        return
    try:
        subprocess.call([sys.executable, script_name])
    except Exception as e:
        print(f"\n{R}[Xatolik yuz berdi]: {e}{RESET}")

def show_accounts_list():
    """Mavjud akkauntlar ro'yxatini jadval ko'rinishida ko'rsatadi."""
    accounts_db = {}
    if os.path.exists(ACCOUNTS_DB):
        try:
            with open(ACCOUNTS_DB, "r", encoding="utf-8") as f:
                accounts_db = json.load(f)
        except Exception:
            pass

    profiles = sorted(glob.glob(os.path.join(PROFILES_DIR, "acc*")),
                      key=lambda x: [int(c) if c.isdigit() else c for c in re.split(r'(\d+)', x)])
    
    if not profiles:
        print(f"\n{Y}[!] Hozircha hech qanday akkaunt qo'shilmagan. 1-punkt orqali qo'shing.{RESET}")
        return

    print(f"\n{C}╔══════╦════════════╦══════════════════════════════════╦════════════════════╗{RESET}")
    print(f"{C}║{W}  #   {C}║{W} Akkaunt    {C}║{W} Ulangan Google Email             {C}║{W} Cookie Holati       {C}║{RESET}")
    print(f"{C}╠══════╬════════════╬══════════════════════════════════╬════════════════════╣{RESET}")

    for idx, p in enumerate(profiles, 1):
        name = os.path.basename(p)
        email = accounts_db.get(name, "Kiritilmagan")
        if len(email) > 30:
            email = email[:27] + "..."
            
        cookie_file = os.path.join(COOKIE_FOLDER, f"{name}.json")
        if os.path.exists(cookie_file):
            try:
                with open(cookie_file, "r", encoding="utf-8") as f:
                    c_count = len(json.load(f))
                cookie_str = f"{G}{c_count} ta cookie{RESET}"
            except Exception:
                cookie_str = f"{Y}Mavjud{RESET}"
        else:
            cookie_str = f"{R}Cookie yo'q{RESET}"

        print(f"{C}║{Y} #{idx:02d}  {C}║{W} {name:<10} {C}║{C} {email:<32} {C}║ {cookie_str:<26} {C}║{RESET}")

    print(f"{C}╚══════╩════════════╩══════════════════════════════════╩════════════════════╝{RESET}")

def main():
    while True:
        stats = get_stats()
        print_header(stats)
        print_menu()

        ans = input(f"{Y}Tanlovingizni kiriting [1, 2, 3, 4, 5, 0]: {RESET}").strip()

        if ans == "1":
            print(f"\n{G}>>> [1] LOGIN: Yangi akkaunt qo'shish dasturi ishga tushmoqda...{RESET}")
            time.sleep(1)
            run_script("login.py")
            input(f"\n{Y}[Asosiy menyuga qaytish uchun ENTER bosing...]{RESET}")

        elif ans == "2":
            print(f"\n{C}>>> [2] SUB: Kanalga obuna bo'lish dasturi ishga tushmoqda...{RESET}")
            time.sleep(1)
            run_script("sub.py")
            input(f"\n{Y}[Asosiy menyuga qaytish uchun ENTER bosing...]{RESET}")

        elif ans == "3":
            print(f"\n{M}>>> [3] KOMENT: Parallel Chat Bot boshqaruv paneli ishga tushmoqda...{RESET}")
            time.sleep(1)
            run_script("kick-chat.py")
            input(f"\n{Y}[Asosiy menyuga qaytish uchun ENTER bosing...]{RESET}")

        elif ans == "4":
            print(f"\n{Y}>>> [4] UPDATE: Cookielarni yangilash dasturi ishga tushmoqda...{RESET}")
            time.sleep(1)
            run_script("update.py")
            input(f"\n{Y}[Asosiy menyuga qaytish uchun ENTER bosing...]{RESET}")

        elif ans == "5":
            show_accounts_list()
            input(f"\n{Y}[Asosiy menyuga qaytish uchun ENTER bosing...]{RESET}")

        elif ans in ["0", "q", "exit"]:
            print(f"\n{G}Dasturdan chiqildi. Xayr, omad! 🚀{RESET}\n")
            break

        else:
            print(f"\n{R}[Xatolik] Noto'g'ri tanlov! Iltimos, 1 dan 5 gacha son yoki 0 kiriting.{RESET}")
            time.sleep(1.5)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n\n{Y}Dastur to'xtatildi. Xayr!{RESET}")
