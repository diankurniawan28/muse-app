"""
Verifikasi umur Muse lewat browser asli: chromium + webcam virtual (videonya sendiri).
Mode:
  webdiag -> buka muse.ai dengan cookie akun 3, dump UI, simpan screenshot.
  webage  -> jalankan alur verifikasi selfie otomatis.
"""
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright

STATE = "/tmp/state"
LOG_PATH = STATE + "/debug_web.log"
MODE = os.environ.get("MUSE_MODE", "webdiag")
BASE = "https://muse.ai"


def LOG(msg):
    os.makedirs(STATE, exist_ok=True)
    with open(LOG_PATH, "a") as f:
        f.write(time.strftime("%H:%M:%S ") + str(msg) + "\n")


def write(p, s):
    open(p, "w", encoding="utf-8").write(s)


def curl(url, path, minsize=10000):
    r = subprocess.run(["curl", "-sL", "-m", "180", "--retry", "6",
                        "--retry-all-errors", "--retry-delay", "2", "-o", path, url],
                       capture_output=True, text=True)
    size = os.path.getsize(path) if os.path.exists(path) else -1
    LOG("curl " + path + " rc=" + str(r.returncode) + " size=" + str(size))
    return path if size > minsize else None


def to_y4m(src, dst, w=480):
    exe = None
    from shutil import which
    exe = which("ffmpeg")
    if not exe:
        try:
            import imageio_ffmpeg
            exe = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as e:
            LOG("no ffmpeg: " + str(e)[:120])
    if not exe:
        return None
    r = subprocess.run([exe, "-y", "-i", src,
                        "-vf", "scale=%d:-2,format=yuv420p" % w,
                        "-r", "15", "-an", dst],
                       capture_output=True, text=True)
    size = os.path.getsize(dst) if os.path.exists(dst) else -1
    LOG("ffmpeg rc=" + str(r.returncode) + " size=" + str(size))
    if r.returncode != 0:
        LOG("ffmpeg err " + (r.stderr or "")[-400:].replace("\n", " "))
    return dst if size > 10000 else None


def load_cookies():
    d = json.load(open(STATE + "/acc2_cookies.json"))
    out = []
    for x in d.get("cookies") or []:
        dom = x.get("domain") or ".muse.ai"
        if "muse" not in dom:
            LOG("skip cookie " + x["name"] + " dom=" + dom)
            continue
        ck = {"name": x["name"], "value": x["value"],
              "domain": dom, "path": x.get("path") or "/"}
        if ck["name"].startswith("__Host-"):
            ck["secure"] = True
        out.append(ck)
    LOG("cookies loaded=" + str(len(out)) + " names=" + ",".join(c["name"] + "@" + c["domain"] for c in out))
    return out


def save_cookies(ctx):
    try:
        ck = ctx.cookies()
        json.dump({"cookies": ck, "csrf": None, "email": "james701890@gmail.com",
                   "tag": "web"}, open(STATE + "/acc2_cookies.json", "w"))
        LOG("cookies saved=" + str(len(ck)))
    except Exception as e:
        LOG("cookies save err " + str(e)[:120])


def dump(page, tag):
    try:
        txt = page.evaluate("() => document.body.innerText")
    except Exception as e:
        txt = "ERR " + str(e)[:120]
    write(tag + ".txt", (txt or "")[:9000])
    try:
        page.screenshot(path=tag + ".png", full_page=False)
    except Exception:
        pass
    LOG(tag + " url=" + page.url + " len=" + str(len(txt or "")))
    LOG(tag + " text=" + (txt or "")[:700].replace("\n", " | "))
    try:
        st = page.evaluate("""async () => {
            const u = '/api/hatch/age-verification/status';
            const r = await fetch(u, {credentials:'include'});
            return r.status + ' ' + (await r.text()).slice(0,320);
        }""")
        LOG(tag + " age_status=" + str(st))
    except Exception as e:
        LOG(tag + " age_status err " + str(e)[:120])


def click_by_text(page, words):
    for w in words:
        for sel in ("button", "a", "[role=button]"):
            try:
                loc = page.get_by_role("button", name=w)
                if loc.count():
                    loc.first.click(timeout=3000)
                    LOG("click button '" + w + "'")
                    return True
            except Exception:
                pass
            try:
                loc = page.locator(sel, has_text=w)
                if loc.count():
                    loc.first.click(timeout=3000)
                    LOG("click " + sel + " '" + w + "'")
                    return True
            except Exception:
                pass
    return False


def make_context(p, y4m):
    args = ["--no-sandbox", "--disable-blink-features=AutomationControlled",
            "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
            "--autoplay-policy=no-user-gesture-required"]
    if y4m:
        args.append("--use-file-for-fake-video-capture=" + y4m)
        LOG("fake video=" + y4m)
    b = p.chromium.launch(headless=True, args=args)
    ctx = b.new_context(locale="en-US", viewport={"width": 1280, "height": 900})
    try:
        ctx.grant_permissions(["camera", "microphone"], origin=BASE)
    except Exception as e:
        LOG("grant err " + str(e)[:100])
    return b, ctx


def main():
    ck = load_cookies()
    video = os.environ.get("MUSE_VIDEO_URL") or ""
    y4m = None
    if video:
        src = curl(video, "/tmp/selfie.mp4", 500000)
        if src:
            y4m = to_y4m(src, "/tmp/selfie.y4m")

    with sync_playwright() as p:
        b, ctx = make_context(p, y4m)
        okc = 0
        for c in ck:
            try:
                ctx.add_cookies([c])
                okc += 1
            except Exception as e:
                LOG("cookie gagal " + c["name"] + " " + str(e)[:120])
        LOG("cookies terpasang=" + str(okc) + "/" + str(len(ck)))
        page = ctx.new_page()
        page.set_default_timeout(45000)

        if MODE == "webdiag":
            page.goto(BASE, wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(15000)
            dump(page, "web_home")
            try:
                els = page.evaluate("""() => Array.from(document.querySelectorAll('button,a,[role=button]'))
                    .slice(0,100).map(e => e.tagName + ':' + (e.innerText||e.getAttribute('aria-label')||'').trim().slice(0,40))
                    .filter(s => s.length > 2)""")
                LOG("elements=" + json.dumps(els)[:1800])
            except Exception as e:
                LOG("elements err " + str(e)[:120])
            if "/onboarding" not in page.url:
                page.goto(BASE + "/onboarding", wait_until="domcontentloaded", timeout=90000)
                page.wait_for_timeout(12000)
                dump(page, "web_onboarding")
                try:
                    els = page.evaluate("""() => Array.from(document.querySelectorAll('button,a,[role=button]'))
                        .slice(0,100).map(e => e.tagName + ':' + (e.innerText||e.getAttribute('aria-label')||'').trim().slice(0,40))
                        .filter(s => s.length > 2)""")
                    LOG("onboarding elements=" + json.dumps(els)[:1800])
                except Exception as e:
                    LOG("onboarding elements err " + str(e)[:120])
            save_cookies(ctx)
            write("result.txt", "webdiag selesai")

        elif MODE == "webage":
            page.goto(BASE, wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(12000)
            dump(page, "web_age_0")
            # masuk ke layar verifikasi
            for words in (["Verify age", "Verify", "Start", "Continue", "Umur", "Verifikasi"]):
                if click_by_text(page, words):
                    page.wait_for_timeout(4000)
                    break
            dump(page, "web_age_1")
            # izin kamera + mulai sesi selfie
            for step in range(6):
                if click_by_text(page, ["Start", "Take selfie", "Begin", "Allow", "Continue", "Get started", "Next"]):
                    LOG("step " + str(step) + " clicked")
                else:
                    LOG("step " + str(step) + " no button")
                page.wait_for_timeout(3000)
                dump(page, "web_age_" + str(step + 2))
                txt = page.evaluate("() => document.body.innerText").lower()
                if any(k in txt for k in ("verif", "success", "approved", "verified")):
                    LOG("kata sukses terlihat")
                    break
            save_cookies(ctx)
            write("result.txt", "webage selesai")

        ctx.close()
        b.close()


try:
    main()
except Exception as e:
    LOG("FATAL " + type(e).__name__ + " " + str(e)[:500])
    try:
        write("result.txt", "fatal: " + str(e)[:300])
    except Exception:
        pass
