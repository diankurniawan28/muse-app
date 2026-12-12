"""
Verifikasi umur Muse lewat browser asli: chromium + webcam virtual (video selfie sendiri).
Mode:
  webdiag -> buka muse.ai dengan cookie akun 3, dump UI + log semua /api/.
  webage  -> sama, tapi kalau layar verifikasi muncul langsung jalankan alur selfie.
"""
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright

STATE = "/tmp/state"
LOG_PATH = STATE + "/debug_web.log"
MODE = os.environ.get("MUSE_MODE", "webdiag")
BASE = "https://muse.ai"
SAFE_BTNS = ["Take video selfie", "Take a video selfie", "Continue", "Start",
             "Allow", "Begin", "Next", "Got it", "Done", "Submit", "Upload",
             "Record", "Try again", "I agree", "Agree", "Enable camera",
             "Turn on camera", "Start recording", "Capture", "Start capture",
             "Begin capture", "Stop", "I'm ready", "Ready", "Capture video"]


def LOG(msg):
    os.makedirs(STATE, exist_ok=True)
    with open(LOG_PATH, "a") as f:
        f.write(time.strftime("%H:%M:%S ") + str(msg)[:600] + "\n")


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
    dims = ""
    pexe = which("ffprobe")
    if pexe:
        try:
            probe = subprocess.run([pexe, "-v", "error", "-select_streams", "v:0",
                                    "-show_entries", "stream=width,height",
                                    "-of", "csv=p=0:s=x", src],
                                   capture_output=True, text=True)
            dims = (probe.stdout or "").strip().splitlines()[0] if probe.stdout else ""
        except Exception as e:
            LOG("probe err " + str(e)[:100])
    LOG("src dims=" + dims)
    if dims in ("720x1280", "1280x720"):
        # sudah diframing manual: jangan kecilkan / jangan letterbox
        vf = "format=yuv420p"
        fps = "30"
    else:
        vf = ("scale=iw*0.7:-2,pad=720:1280:(ow-iw)/2:(oh-ih)/2:color=black,"
              "scale=%d:-2,format=yuv420p" % w)
        fps = "15"
    r = subprocess.run([exe, "-y", "-i", src, "-vf", vf,
                        "-r", fps, "-an", dst],
                       capture_output=True, text=True)
    size = os.path.getsize(dst) if os.path.exists(dst) else -1
    LOG("ffmpeg rc=" + str(r.returncode) + " size=" + str(size))
    if r.returncode != 0:
        LOG("ffmpeg err " + (r.stderr or "")[-300:].replace("\n", " "))
    return dst if size > 10000 else None


def load_cookies():
    d = json.load(open(STATE + "/acc2_cookies.json"))
    out = []
    for x in d.get("cookies") or []:
        dom = x.get("domain") or ".muse.ai"
        if "muse" not in dom:
            continue
        ck = {"name": x["name"], "value": x["value"], "path": x.get("path") or "/"}
        if ck["name"].startswith("__Host-"):
            ck["url"] = BASE + "/"
            ck["secure"] = True
        else:
            ck["domain"] = dom
        out.append(ck)
    LOG("cookies loaded=" + str(len(out)) + " names=" + ",".join(c["name"] for c in out))
    return out


def save_cookies(ctx):
    try:
        ck = ctx.cookies()
        json.dump({"cookies": ck, "csrf": None, "email": "james701890@gmail.com",
                   "tag": "web"}, open(STATE + "/acc2_cookies.json", "w"))
        LOG("cookies saved=" + str(len(ck)))
    except Exception as e:
        LOG("cookies save err " + str(e)[:120])


def install_cookies(ctx, ck):
    ok = 0
    for c in ck:
        try:
            ctx.add_cookies([c])
            ok += 1
        except Exception as e:
            LOG("cookie gagal " + c["name"] + " " + str(e)[:100])
    LOG("cookies terpasang=" + str(ok) + "/" + str(len(ck)))


def dump(page, tag, shot=True):
    try:
        txt = page.evaluate("() => document.body.innerText") or ""
    except Exception:
        txt = ""
    write(tag + ".txt", txt[:9000])
    if shot:
        try:
            page.screenshot(path=tag + ".png", full_page=False)
        except Exception:
            pass
    LOG(tag + " url=" + page.url + " text=" + txt[:300].replace("\n", " | "))


def status(page):
    try:
        return page.evaluate("""async () => {
            const r = await fetch('/api/hatch/age-verification/status', {credentials:'include'});
            return r.status + ' ' + (await r.text()).slice(0,400);
        }""")
    except Exception as e:
        return "ERR " + str(e)[:100]


def buttons(page):
    try:
        return page.evaluate("""() => Array.from(document.querySelectorAll('button,[role=button]'))
            .map(e => (e.innerText||e.getAttribute('aria-label')||'').trim()).filter(Boolean).slice(0,25)""")
    except Exception:
        return []


def click_safe(page, logtag=""):
    for w in SAFE_BTNS:
        try:
            loc = page.get_by_role("button", name=w, exact=True)
            if loc.count() and loc.first.is_visible():
                loc.first.click(timeout=2500)
                LOG(logtag + " klik '" + w + "'")
                return w
        except Exception:
            pass
    return None


def main():
    ck = load_cookies()
    src = None
    local = "/tmp/media/video.mp4"
    if os.path.exists(local) and os.path.getsize(local) > 500000:
        src = local
        LOG("video dari muse-media size=" + str(os.path.getsize(local)))
    elif os.path.exists("/tmp/selfie.mp4") and os.path.getsize("/tmp/selfie.mp4") > 500000:
        src = "/tmp/selfie.mp4"
        LOG("video dari /tmp/selfie.mp4 size=" + str(os.path.getsize(src)))
    else:
        cands = [
            os.environ.get("MUSE_VIDEO_URL") or "",
            "http://77.216.146.14:18123/selfie.mp4",
            "https://tmpfiles.org/dl/w9AIOe3fwwaF/selfie.mp4",
        ]
        for u in cands:
            if not u:
                continue
            src = curl(u, "/tmp/selfie.mp4", 500000)
            if src:
                LOG("video ok dari " + u[:80])
                break
    y4m = to_y4m(src, "/tmp/selfie.y4m") if src else None

    args = ["--no-sandbox", "--disable-blink-features=AutomationControlled",
            "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
            "--autoplay-policy=no-user-gesture-required"]
    if y4m:
        args.append("--use-file-for-fake-video-capture=" + y4m)
        LOG("fake video=" + y4m)

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=args)
        ctx = b.new_context(locale="en-US", viewport={"width": 1280, "height": 900})
        try:
            ctx.grant_permissions(["camera", "microphone"])
        except Exception as e:
            LOG("grant err " + str(e)[:100])
        install_cookies(ctx, ck)
        page = ctx.new_page()
        page.set_default_timeout(45000)

        def on_resp(r):
            if "/api/" in r.url:
                body = ""
                try:
                    if r.status >= 300 or "age-verification" in r.url:
                        body = r.text()[:180].replace("\n", " ")
                except Exception:
                    pass
                LOG("RESP " + str(r.status) + " " + r.url.replace(BASE, "")[:90] + " " + body)

        page.on("response", on_resp)
        page.on("console", lambda m: LOG("console " + m.type + " " + m.text[:160])
                if m.type in ("error", "warning") else None)

        page.goto(BASE, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(12000)
        dump(page, "webage_0")
        LOG("status0 " + str(status(page)))

        txt = (page.evaluate("() => document.body.innerText") or "").lower()
        if "confirm your age" not in txt:
            LOG("bukan layar verifikasi, berhenti di sini")
            try:
                page.goto(BASE + "/access/verification", wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(8000)
                dump(page, "webage_direct")
                LOG("status_direct " + str(status(page)))
            except Exception as e:
                LOG("direct err " + str(e)[:120])
            save_cookies(ctx)
            write("result.txt", "webage: layar verifikasi tidak muncul")
            ctx.close()
            b.close()
            return

        # layar verifikasi ada: masuk alur selfie
        try:
            page.get_by_role("button", name="Take a video selfie").click(timeout=8000)
            LOG("klik Take a video selfie")
        except Exception as e:
            LOG("klik selfie err " + str(e)[:150])
            try:
                page.locator("button", has_text="selfie").first.click(timeout=4000)
                LOG("klik selfie fallback")
            except Exception as e2:
                LOG("fallback err " + str(e2)[:120])
        page.wait_for_timeout(5000)
        dump(page, "webage_1")
        LOG("status1 " + str(status(page)))

        done = False
        for i in range(40):
            ap = page
            if len(ctx.pages) > 1:
                for pg in ctx.pages:
                    if pg != page:
                        ap = pg
                        LOG("page kedua " + pg.url)
                        break
            try:
                for fr in ap.frames:
                    if fr != ap.main_frame:
                        LOG("frame " + fr.url[:110])
            except Exception:
                pass
            btns = buttons(ap)
            if btns:
                LOG("w" + str(i) + " buttons=" + json.dumps(btns)[:400])
            clicked = click_safe(ap, "w" + str(i))
            if not clicked:
                try:
                    t = page.evaluate("() => document.body.innerText") or ""
                    LOG("w" + str(i) + " text=" + t[:260].replace("\n", " | "))
                except Exception:
                    pass
            page.wait_for_timeout(4000)
            if i % 6 == 5:
                try:
                    page.screenshot(path="webage_w%d.png" % i)
                except Exception:
                    pass
            st = str(status(page))
            if any(s in st for s in ('"state":"PENDING"', '"state":"VERIFIED"', '"state":"APPROVED"', '"state":"PROCESSING"')):
                LOG("STATUS BERUBAH " + st)
                dump(page, "webage_final")
                done = True
                break
        if not done:
            dump(page, "webage_final")
            LOG("loop selesai tanpa perubahan status")

        save_cookies(ctx)
        write("result.txt", "webage selesai status=" + str(status(page))[:300])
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
