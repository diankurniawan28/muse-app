import json, os, subprocess, sys, time, tarfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright

def LOG(msg):
    with open("debug.log", "a") as f:
        f.write(time.strftime("[%H:%M:%S] ") + str(msg) + "\n")

def write(p, s):
    open(p, "w").write(s)

def git_final(msg):
    subprocess.run(["git", "config", "user.email", "actions@github.com"], check=True)
    subprocess.run(["git", "config", "user.name", "muse-bot"], check=True)
    subprocess.run(["git", "add", "-A"], check=True)
    subprocess.run(["git", "commit", "-m", msg, "--allow-empty"], check=True)
    subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    p = subprocess.run(["git", "push"], capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
    LOG("final push rc=" + str(p.returncode))

STATE = "/tmp/state"
PROFILE = STATE + "/museprof"

def close_modals(page):
    for i in range(4):
        if not page.query_selector("[role=dialog]"):
            return
        page.keyboard.press("Escape")
        page.wait_for_timeout(1200)
        if page.query_selector("[role=dialog]"):
            for sel in ('[role=dialog] button[aria-label="Close"]', '[role=dialog] [data-slot="dialog-content"] button'):
                try:
                    page.locator(sel).first.click(force=True, timeout=2000)
                    page.wait_for_timeout(1000)
                    break
                except Exception:
                    pass

def find_composer(page, timeout_s=60):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for sel in ('textarea[aria-label="Message"]', "textarea", '[contenteditable="true"]'):
            try:
                loc = page.locator(sel).first
                if loc.count() and loc.is_visible():
                    return loc, sel
            except Exception:
                pass
        page.wait_for_timeout(2000)
    return None, None

LOG("=== run start")
cookies = json.load(open(STATE + "/cookies.json"))
ck = [{"name": x["name"], "value": x["value"], "domain": x["domain"], "path": x.get("path") or "/"} for x in cookies["cookies"] if "muse" in (x.get("domain") or "")]

MSG = ("Lanjutkan ganti UI dan UX aplikasi multi-profil Muse yang kamu bikin tadi. Rombak total tampilannya, "
       "bukan cuma ganti warna: ganti tata letak, gaya visual, animasi, dan alur pemakaiannya jadi versi baru "
       "yang lebih bersih, modern, dan enak dipakai di HP. Setelah selesai, build APK barunya, kirim ke chat ini, "
       "dan tulis ringkasan apa saja yang berubah.")

try:
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(PROFILE, headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"], locale="en-US", viewport={"width": 1440, "height": 900})
        ctx.add_cookies(ck)
        page = ctx.new_page()
        page.goto("https://muse.ai/", wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(20000)
        close_modals(page)
        loc, sel = find_composer(page)
        if not loc:
            info = page.evaluate("() => ({url: location.href, title: document.title, text: (document.body ? document.body.innerText.slice(0, 800) : '')})")
            LOG("no composer " + json.dumps(info)[:800])
            page.screenshot(path="chat.png")
            write("result.txt", "no_composer")
            git_final("state: no composer")
            sys.exit(0)
        LOG("composer found: " + sel)
        try:
            loc.click(force=True, timeout=8000)
        except Exception:
            page.evaluate("() => { const t = document.querySelector('textarea'); if (t) t.focus(); }")
        page.keyboard.type(MSG, delay=15)
        page.wait_for_timeout(800)
        page.keyboard.press("Enter")
        LOG("sent")
        page.wait_for_timeout(70000)
        txt = page.evaluate("() => document.body.innerText")
        write("chat_dump.txt", txt)
        page.screenshot(path="chat.png")
        write("result.txt", json.dumps({"len": len(txt)}))
        LOG("dump len=" + str(len(txt)))
        ctx.close()
    git_final("state: done")
except Exception as e:
    LOG("ERR " + type(e).__name__ + " " + str(e)[:400])
    write("result.txt", "error")
    git_final("state: error")
