import base64, json, os, subprocess, sys, time, re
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

LOG("=== download run")
cookies = json.load(open(STATE + "/cookies.json"))
ck = [{"name": x["name"], "value": x["value"], "domain": x["domain"], "path": x.get("path") or "/"} for x in cookies["cookies"] if "muse" in (x.get("domain") or "")]

try:
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(PROFILE, headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"], locale="en-US", viewport={"width": 1440, "height": 900})
        ctx.add_cookies(ck)
        page = ctx.new_page()
        page.goto("https://muse.ai/", wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(20000)
        close_modals(page)
        page.wait_for_timeout(3000)

        info = page.evaluate("""() => {
          const out = {links: [], widget: null, widgets: 0};
          document.querySelectorAll('a[href]').forEach(a => {
            const h = a.href || '';
            if (h.includes('.apk') || h.includes('.zip') || h.startsWith('blob:') || h.includes('download')) out.links.push(h.slice(0, 300));
          });
          const els = [...document.querySelectorAll('*')].filter(e => e.children.length === 0 && e.textContent && e.textContent.trim() === 'muse-paralel-v4.0.apk');
          if (els.length) {
            let p = els[0];
            for (let i = 0; i < 7 && p.parentElement; i++) p = p.parentElement;
            out.widget = p.outerHTML.slice(0, 5000);
          }
          return out;
        }""")
        LOG("links " + json.dumps(info.get("links"))[:1200])
        write("widget.html", info.get("widget") or "none")
        LOG("widget len=" + str(len(info.get("widget") or "")))
        ctx.close()
except Exception as e:
    LOG("ERR " + type(e).__name__ + " " + str(e)[:400])
    write("result.txt", "error")
git_final("state: inspected")
