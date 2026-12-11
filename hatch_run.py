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

def seed():
    if os.path.exists(STATE + "/cookies.json"):
        LOG("state present")
        return True
    if os.path.exists("state.bin") and os.path.exists("seed_key.txt"):
        pw = open("seed_key.txt").read().strip()
        env = dict(os.environ, SEEDPASS=pw)
        r = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-pass", "env:SEEDPASS", "-in", "state.bin", "-out", "/tmp/seed.tar.gz"], capture_output=True, text=True, env=env)
        if r.returncode:
            LOG("decrypt fail " + r.stderr[:200]); return False
        os.makedirs(STATE, exist_ok=True)
        with tarfile.open("/tmp/seed.tar.gz") as t: t.extractall(STATE)
        os.remove("state.bin"); os.remove("seed_key.txt")
        LOG("seeded from state.bin")
        return os.path.exists(STATE + "/cookies.json")
    LOG("no state, no seed")
    return False

LOG("=== run start")
if not seed():
    write("result.txt", "seed_needed")
    git_final("state: seed needed")
else:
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
            page.wait_for_timeout(15000)
            if page.query_selector("[role=dialog]"):
                page.keyboard.press("Escape")
                page.wait_for_timeout(1500)
                if page.query_selector("[role=dialog]"):
                    page.locator("[role=dialog] button").first.click(force=True)
                    page.wait_for_timeout(1500)
            ta = page.locator('textarea[aria-label="Message"]')
            ta.wait_for(state="visible", timeout=20000)
            ta.click(force=True, timeout=10000)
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
