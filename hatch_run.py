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
TARBALL = STATE + "/state.tar.gz"

def restore():
    os.makedirs(STATE, exist_ok=True)
    if os.path.exists(STATE + "/cookies.json"):
        return True
    r = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-pass", "env:MUSE_PASS", "-in", "state.bin", "-out", TARBALL], capture_output=True, text=True)
    if r.returncode:
        LOG("decrypt fail " + r.stderr[:200]); return False
    with tarfile.open(TARBALL) as t: t.extractall(STATE)
    return os.path.exists(STATE + "/cookies.json")

def archive():
    if os.path.isdir(PROFILE) and os.path.exists(STATE + "/cookies.json"):
        with tarfile.open(TARBALL, "w:gz") as t:
            t.add(PROFILE, arcname="museprof")
            t.add(STATE + "/cookies.json", arcname="cookies.json")
        r = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-salt", "-pbkdf2", "-iter", "200000", "-pass", "env:MUSE_PASS", "-in", TARBALL, "-out", "state.bin"], capture_output=True, text=True)
        if r.returncode == 0:
            return os.path.getsize("state.bin")
    return -1

LOG("=== run start")
if not restore():
    write("result.txt", "restore_failed")
    git_final("state: restore failed")
else:
    cookies = json.load(open(STATE + "/cookies.json"))
    ck = [{"name": x["name"], "value": x["value"], "domain": x["domain"], "path": x.get("path") or "/"} for x in cookies["cookies"] if "muse" in (x.get("domain") or "")]

    MSG = ("Lanjutkan ganti UI dan UX aplikasi multi-profil Muse yang kamu bikin tadi. Rombak total tampilannya, "
           "bukan cuma ganti warna: ganti tata letak, gaya visual, animasi, dan alur pemakaiannya jadi versi baru "
           "yang lebih bersih, modern, dan enak dipakai di HP. Setelah selesai, build APK barunya, kirim ke chat ini, "
           "dan tulis ringkasan apa saja yang berubah.")

    out = {}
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
            out["len"] = len(txt)
            LOG("dump len=" + str(len(txt)))
            ctx.close()
        LOG("profile size=" + str(archive()))
        write("result.txt", json.dumps(out))
        git_final("state: done")
    except Exception as e:
        LOG("ERR " + type(e).__name__ + " " + str(e)[:400])
        write("result.txt", "error")
        try: archive()
        except Exception: pass
        git_final("state: error")
