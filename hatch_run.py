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

LOG("=== fetch files run")
cookies = json.load(open(STATE + "/cookies.json"))
ck = [{"name": x["name"], "value": x["value"], "domain": x["domain"], "path": x.get("path") or "/"} for x in cookies["cookies"] if "muse" in (x.get("domain") or "")]

def grab(ctx, page, url, out):
    r = ctx.request.get(url, max_retries=2)
    LOG("get " + out + " " + str(r.status) + " len=" + str(len(r.body())))
    if r.status == 200:
        b = r.body()
        if b[:4] == b"PK\x03\x04":
            open(out, "wb").write(b)
            LOG("saved " + out + " size=" + str(len(b)))
            return True
        LOG("not zip: " + repr(b[:40]))
    return False

try:
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(PROFILE, headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"], locale="en-US", viewport={"width": 1440, "height": 900})
        ctx.add_cookies(ck)
        page = ctx.new_page()
        page.goto("https://muse.ai/", wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(20000)
        close_modals(page)
        page.wait_for_timeout(3000)

        links = page.evaluate("""() => {
          const want = ['muse-paralel-v4.0.apk', 'muse-paralel-sumber.zip'];
          const found = {};
          for (const a of document.querySelectorAll('a[href]')) {
            const h = a.href || '';
            for (const w of want) if (h.includes(w)) found[w] = h;
          }
          for (const w of want) {
            if (found[w]) continue;
            const el = [...document.querySelectorAll('*')].find(e => e.children.length === 0 && e.textContent && e.textContent.trim() === w);
            if (!el) continue;
            let p = el;
            for (let i = 0; i < 8 && p.parentElement; i++) {
              p = p.parentElement;
              const a = p.querySelector && p.querySelector('a[href]');
              if (a && a.href) { found[w] = a.href; break; }
            }
          }
          return found;
        }""")
        LOG("links " + json.dumps(links)[:800])
        ok = True
        if "muse-paralel-v4.0.apk" in links:
            ok = grab(ctx, page, links["muse-paralel-v4.0.apk"], "muse-paralel-v4.0.apk") and ok
        else:
            LOG("apk link missing"); ok = False
        if "muse-paralel-sumber.zip" in links:
            grab(ctx, page, links["muse-paralel-sumber.zip"], "muse-paralel-sumber.zip")
        ctx.close()
    write("result.txt", json.dumps({"ok": ok}))
except Exception as e:
    LOG("ERR " + type(e).__name__ + " " + str(e)[:400])
    write("result.txt", "error")
git_final("state: files fetched")
