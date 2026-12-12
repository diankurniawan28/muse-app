"""
Verifikasi umur Muse: feed kamera dari canvas (video Dian), dikendalikan sesuai
prompt gerakan yang muncul di layar. Tanpa file Y4M statis: getUserMedia
di-override, jadi halaman melihat gerakan yang benar saat diminta.
Mode: webcanv
"""
import base64, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright

STATE = "/tmp/state"
LOG_PATH = STATE + "/debug_canv.log"
BASE = "https://muse.ai"
SRC = "/tmp/selfie.mp4"
SAFE_BTNS = ["Take video selfie", "Take a video selfie", "Continue", "Start",
             "Allow", "Begin", "Next", "Got it", "Done", "Submit", "Upload",
             "I agree", "Agree", "Enable camera", "Turn on camera", "I'm ready",
             "Ready"]

# rentang detik di video sumber
R_NEUTRAL = (5.2, 6.6)
R_RIGHT = (0.75, 2.9)
R_UP = (2.55, 4.9)
R_LEFT = (6.15, 8.45)

INIT_JS = r"""
(() => {
  window.__feed = {range: [5.2, 6.5], src: null};
  const md = navigator.mediaDevices;
  if (!md) return;
  md.getUserMedia = async (constraints) => {
    const v = document.createElement('video');
    v.src = window.__feed.src;
    v.muted = true; v.loop = true; v.playsInline = true;
    v.style.position = 'fixed'; v.style.left = '-9999px'; v.style.width = '2px';
    document.documentElement.appendChild(v);
    await new Promise((res, rej) => {
      v.onloadeddata = () => res();
      v.onerror = () => rej(new Error('video load error'));
      v.load();
    });
    try { await v.play(); } catch (e) {}
    const c = document.createElement('canvas');
    c.width = 720; c.height = 1280;
    const ctx = c.getContext('2d');
    window.__feed.zoom = window.__feed.zoom || 1.0;
    const tick = () => {
      const r = window.__feed.range;
      if (r && (v.currentTime < r[0] - 0.01 || v.currentTime > r[1])) {
        try { v.currentTime = r[0]; } catch (e) {}
      }
      try {
        const z = window.__feed.zoom || 1.0;
        v.playbackRate = window.__feed.rate || 0.8;
        const w = 720 * z, h = 1280 * z;
        ctx.drawImage(v, 0, 0, 720, 1280, (720 - w) / 2, (1280 - h) / 2, w, h);
      } catch (e) {}
      window.__feed.t = v.currentTime;
      window.__feed.frames = (window.__feed.frames || 0) + 1;
      requestAnimationFrame(tick);
    };
    tick();
    const st = c.captureStream(30);
    try {
      const ac = new (window.AudioContext || window.webkitAudioContext)();
      const dst = ac.createMediaStreamDestination();
      const osc = ac.createOscillator();
      const g = ac.createGain();
      g.gain.value = 0.0001;
      osc.connect(g); g.connect(dst); osc.start();
      dst.stream.getAudioTracks().forEach(t => st.addTrack(t));
    } catch (e) {}
    window.__feed.stream = st;
    return st;
  };
  md.enumerateDevices = async () => ([{deviceId: 'canvas-cam', kind: 'videoinput',
    label: 'FaceTime HD Camera', groupId: 'g1'}]);
})();
"""


def LOG(msg):
    os.makedirs(STATE, exist_ok=True)
    with open(LOG_PATH, "a") as f:
        f.write(time.strftime("%H:%M:%S ") + str(msg)[:800] + "\n")


def write(p, s):
    open(p, "w", encoding="utf-8").write(s)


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
    LOG("cookies loaded=" + str(len(out)))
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


def dump(page, tag, shot=False):
    try:
        txt = page.evaluate("() => document.body.innerText") or ""
    except Exception:
        txt = ""
    write(tag + ".txt", txt[:9000])
    if shot:
        try:
            page.screenshot(path=tag + ".png")
        except Exception:
            pass
    LOG(tag + " url=" + page.url + " text=" + txt[:260].replace("\n", " | "))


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


def click_safe(page, tag):
    for w in SAFE_BTNS:
        try:
            loc = page.get_by_role("button", name=w, exact=False)
            if loc.count() and loc.first.is_visible():
                loc.first.click(timeout=2500)
                LOG(tag + " klik '" + w + "'")
                return w
        except Exception:
            pass
    return None


def set_range(page, rng, label):
    try:
        page.evaluate("""(r) => { window.__feed.range = r; }""", [rng[0], rng[1]])
        LOG("range " + label + "=" + str(rng))
    except Exception as e:
        LOG("range err " + str(e)[:80])


def pick_range(txt, flip):
    t = " ".join((txt or "").lower().split())
    if "to the right" in t:
        return ("LEFT" if flip else "RIGHT", R_LEFT if flip else R_RIGHT)
    if "to the left" in t:
        return ("RIGHT" if flip else "LEFT", R_RIGHT if flip else R_LEFT)
    if "upwards" in t or "your head up" in t or "look up" in t:
        return ("UP", R_UP)
    return ("NEUTRAL", R_NEUTRAL)


def main():
    try:
        os.makedirs(STATE, exist_ok=True)
        open(LOG_PATH, "w").close()
    except Exception:
        pass
    if not os.path.exists(SRC) or os.path.getsize(SRC) < 100000:
        write("result.txt", "src video belum ada")
        return
    b64 = base64.b64encode(open(SRC, "rb").read()).decode()
    data_url = "data:video/mp4;base64," + b64
    LOG("video b64 len=" + str(len(b64)))

    ck = load_cookies()
    args = ["--no-sandbox", "--disable-blink-features=AutomationControlled",
            "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"]

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=args)
        ctx = b.new_context(locale="en-US", viewport={"width": 1280, "height": 900})
        try:
            ctx.grant_permissions(["camera", "microphone"])
        except Exception:
            pass
        ctx.add_init_script(INIT_JS)
        install_cookies(ctx, ck)
        page = ctx.new_page()
        page.set_default_timeout(45000)

        def on_resp(r):
            if "/api/" in r.url:
                body = ""
                try:
                    if r.status >= 300 or "age-verification" in r.url:
                        body = r.text()[:160].replace("\n", " ")
                except Exception:
                    pass
                LOG("RESP " + str(r.status) + " " + r.url.replace(BASE, "")[:90] + " " + body)

        page.on("response", on_resp)
        txt = ""
        for attempt in range(5):
            if attempt == 0:
                page.goto(BASE, wait_until="domcontentloaded", timeout=90000)
            else:
                page.goto(BASE + "/access/verification", wait_until="domcontentloaded",
                          timeout=90000)
            page.wait_for_timeout(7000 if attempt == 0 else 5000)
            dump(page, "canv_%d" % attempt)
            LOG("status0 " + str(status(page)))
            txt = (page.evaluate("() => document.body.innerText") or "").lower()
            if "confirm your age" in txt:
                break
            if "429" in str(status(page)):
                LOG("429 saat load, jeda 60s")
                page.wait_for_timeout(60000)
                continue
            if "waitlist" in txt:
                LOG("waitlist, coba lagi")
                page.wait_for_timeout(20000)
                continue
            LOG("layar lain, ulangi")
            page.wait_for_timeout(45000 if attempt else 15000)

        if "confirm your age" not in txt:
            save_cookies(ctx)
            write("result.txt", "webcanv: layar verifikasi tidak muncul")
            ctx.close()
            b.close()
            return

        # pasang sumber video sebelum kamera dipanggil
        try:
            ok = page.evaluate("""(b64) => {
                try {
                    const bin = atob(b64);
                    const arr = new Uint8Array(bin.length);
                    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
                    window.__feed.src = URL.createObjectURL(new Blob([arr], {type: 'video/mp4'}));
                    return 'blob';
                } catch (e) { return 'err ' + e.message; }
            }""", b64)
            LOG("src video terpasang: " + str(ok))
        except Exception as e:
            LOG("src err " + str(e)[:120])

        try:
            page.get_by_role("button", name="Take a video selfie").click(timeout=8000)
            LOG("klik Take a video selfie")
        except Exception as e:
            LOG("klik selfie err " + str(e)[:140])

        done = False
        flip = os.environ.get("MUSE_FLIP", "1") != "0"
        last_lbl, same_since = "", time.time()
        zoom = 1.0
        last_rng = None
        last_text = ""
        for i in range(200):
            ap = page
            if len(ctx.pages) > 1:
                for pg in ctx.pages:
                    if pg != page:
                        ap = pg
                        break
            try:
                t = ap.evaluate("() => document.body.innerText") or ""
            except Exception:
                t = ""
            lbl, rng = pick_range(t, flip)

            # kalau macet > 8 detik di prompt yang sama, balik arah (feed mungkin mirror)
            if lbl != last_lbl:
                last_lbl, same_since = lbl, time.time()
            elif lbl in ("LEFT", "RIGHT") and time.time() - same_since > 8:
                flip = not flip
                lbl, rng = pick_range(t, flip)
                same_since = time.time()
                LOG("flip arah jadi " + str(flip))
            if rng != last_rng:
                set_range(ap, rng, lbl)
                last_rng = rng

            # atur skala wajah sesuai petunjuk framing
            tl = " ".join((t or "").lower().split())
            if tl != last_text:
                LOG("prompt: " + tl[:120])
                last_text = tl
            nz = zoom
            if "whole face is visible" in tl or "move further away" in tl:
                nz = max(0.7, zoom - 0.04)
            elif "move closer" in tl:
                nz = min(1.5, zoom + 0.06)
            if abs(nz - zoom) > 1e-6:
                zoom = nz
                LOG("zoom -> " + str(round(zoom, 2)) + " (" + tl[:60].replace("\n", " ") + ")")
            try:
                ap.evaluate("(z) => { window.__feed.zoom = z; }", zoom)
            except Exception:
                pass

            LOG("hb i=" + str(i) + " lbl=" + lbl + " zoom=" + str(round(zoom, 2)) +
                " len=" + str(len(t)) + " head=" + tl[:40])
            bt = buttons(ap)
            if bt:
                LOG("w" + str(i) + " buttons=" + json.dumps(bt)[:300])
            if i % 3 == 0:
                LOG("w" + str(i) + " text=" + t[:200].replace("\n", " | "))
            click_safe(ap, "w" + str(i))

            try:
                fr = ap.evaluate("() => window.__feed && ({f: window.__feed.frames||0, t: window.__feed.t})")
                if i % 5 == 0:
                    LOG("feed " + str(fr))
            except Exception:
                pass

            page.wait_for_timeout(400)
            st = ""
            if i % 12 == 0:
                st = str(status(page))
                if "429" in st:
                    LOG("kena 429, jeda 20s")
                    page.wait_for_timeout(20000)
            if any(s in st for s in ('"state":"PENDING"', '"state":"VERIFIED"',
                                     '"state":"APPROVED"', '"state":"PROCESSING"',
                                     '"state":"FAILED"')):
                LOG("STATUS BERUBAH " + st)
                dump(page, "canv_final", shot=True)
                done = True
                break

        if not done:
            dump(page, "canv_final", shot=True)
            LOG("loop selesai tanpa perubahan status")

        save_cookies(ctx)
        write("result.txt", "webcanv selesai " + str(status(page))[:300])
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
