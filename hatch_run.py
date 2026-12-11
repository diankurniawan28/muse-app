import json, os, subprocess, sys, time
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

LOG("=== trusted network probe")
cookies = json.load(open(STATE + "/cookies.json"))
ck = [{"name": x["name"], "value": x["value"], "domain": x["domain"], "path": x.get("path") or "/"} for x in cookies["cookies"] if "muse" in (x.get("domain") or "")]

try:
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(PROFILE, headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"], locale="en-US", viewport={"width": 1440, "height": 1200})
        ctx.add_cookies(ck)
        page = ctx.new_page()
        for name, url in (("trusted", "https://muse.ai/subscriptions?settings_tab=trusted-network"),
                          ("shared", "https://muse.ai/shared-agents")):
            page.goto(url, wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(15000)
            close_modals(page)
            page.wait_for_timeout(2000)
            txt = page.evaluate("() => document.body.innerText")
            write(name + ".txt", txt)
            page.screenshot(path=name + ".png", full_page=True)
            LOG(name + " " + page.url + " len=" + str(len(txt)))
            LOG(name + " text: " + txt[:700].replace("\n", " | "))
        ctx.close()
    write("result.txt", "ok")
except Exception as e:
    LOG("ERR " + type(e).__name__ + " " + str(e)[:400])
    write("result.txt", "error")
git_final("state: trusted probed")
