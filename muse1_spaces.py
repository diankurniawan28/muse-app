"""Buka halaman /spaces dan /shared-agents sebagai akun 1 (Playwright).

Login lewat HTTP native (OTP), lalu cookie dipindah ke browser Playwright
supaya halaman app merender data asli dari VM Muse. Hanya membaca.
"""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from musepy.client import BASE, MuseClient  # noqa: E402

EMAIL = os.environ.get("MUSE_EMAIL", "raven112390@gmail.com")
FP = os.environ.get("MUSE_FP", "chrome136")
LOG_PATH = "run4.log"

PAGES = [
    ("spaces", "https://muse.ai/spaces"),
    ("agents", "https://muse.ai/shared-agents"),
    ("chat", "https://muse.ai/"),
]


def LOG(msg):
    with open(LOG_PATH, "a") as f:
        f.write(time.strftime("[%H:%M:%S] ") + msg + "\n")


def write(name, text):
    with open(name, "w") as f:
        f.write(text)


def read_code(path="otp1.txt"):
    try:
        subprocess.run(["git", "fetch", "--depth=1", "origin", "main"],
                       capture_output=True, text=True, timeout=40,
                       stdin=subprocess.DEVNULL)
        r = subprocess.run(["git", "show", "FETCH_HEAD:" + path],
                           capture_output=True, text=True, timeout=30,
                           stdin=subprocess.DEVNULL)
        txt = r.stdout.strip()
    except Exception as e:
        LOG("read err " + type(e).__name__)
        return None
    if re.fullmatch(r"\d{6}", txt or ""):
        return txt
    return None


def login():
    c = MuseClient(impersonate=FP, lang="ja")
    c.open_home()
    c.restart()
    c.send_otp(EMAIL)
    LOG("OTP_SENT")
    code = None
    start = time.time()
    while time.time() - start < 1200:
        code = read_code()
        if code:
            LOG("GOT_OTP")
            break
        time.sleep(6)
    if not code:
        return None
    resp = c.confirm_otp(code)
    LOG("confirm state=" + str((resp or {}).get("registration_state")))
    if (resp or {}).get("registration_state") == "account_selection_required":
        accs = (resp or {}).get("accounts") or []
        if accs:
            body = {"account_id": str(accs[0].get("account_id")),
                    "remember_device": True,
                    "supports_muse_link_transparency": True}
            sr = c.s.post(BASE + "/api/auth/native/select-account",
                          impersonate=c.fp, headers=c._auth_headers(),
                          data=json.dumps(body))
            LOG("select " + str(sr.status_code))
    return c


def cookies_for_browser(c):
    jar = []
    try:
        items = list(c.s.cookies.jar)
    except Exception:
        items = []
    for ck in items:
        name = getattr(ck, "name", None) or ck.get("name")
        value = getattr(ck, "value", None) or ck.get("value")
        dom = getattr(ck, "domain", None) or ""
        path = getattr(ck, "path", None) or "/"
        if not name or value is None:
            continue
        jar.append({"name": name, "value": str(value),
                    "domain": dom or ".muse.ai", "path": path,
                    "secure": True, "httpOnly": False, "sameSite": "Lax"})
    return jar


def main():
    LOG("=== spaces probe email=" + EMAIL)
    c = login()
    if not c:
        write("result.txt", "otp_timeout")
        return
    jar = cookies_for_browser(c)
    LOG("cookies=" + str(len(jar)))

    from playwright.sync_api import sync_playwright

    out = {}
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--no-sandbox"])
        ctx = br.new_context(locale="ja-JP", viewport={"width": 1280, "height": 900})
        try:
            ctx.add_cookies(jar)
        except Exception as e:
            LOG("add_cookies err " + str(e)[:160])
        page = ctx.new_page()
        for name, url in PAGES:
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(9000)
                txt = page.inner_text("body")
                txt = re.sub(r"\n{3,}", "\n\n", txt)
                page.screenshot(path="page_%s.png" % name, full_page=False)
                from urllib.parse import urlparse
                out[name] = {"url": page.url, "len": len(txt), "text": txt[:3000]}
                LOG("PAGE " + name + " url=" + page.url + " len=" + str(len(txt)))
                write("page_%s.txt" % name, txt[:20000])
            except Exception as e:
                LOG("PAGE " + name + " err " + type(e).__name__ + ": " + str(e)[:160])
                out[name] = {"err": type(e).__name__}
        br.close()
    write("result.txt", json.dumps(out)[:9000])
    LOG("DONE")


try:
    main()
except Exception as e:
    LOG("ERR " + type(e).__name__ + ": " + str(e)[:300])
    try:
        write("result.txt", "error: " + type(e).__name__ + ": " + str(e)[:200])
    except Exception:
        pass
finally:
    try:
        subprocess.run(["git", "config", "user.email", "actions@github.com"], check=True)
        subprocess.run(["git", "config", "user.name", "muse-bot"], check=True)
        if os.path.exists("otp1.txt"):
            subprocess.run(["git", "rm", "--cached", "-q", "otp1.txt"], check=False)
        subprocess.run(["git", "add", "result.txt"], check=True)
        subprocess.run(["git", "commit", "-m", "state: spaces probe", "--allow-empty"], check=True)
        subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"],
                       capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
        p2 = subprocess.run(["git", "push"], capture_output=True, text=True,
                            timeout=60, stdin=subprocess.DEVNULL)
        LOG("push rc=" + str(p2.returncode))
    except Exception as e:
        LOG("commit err " + str(e)[:200])
