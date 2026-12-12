"""Pendaftaran akun Muse kedua (protocol-only, tanpa browser).

Mode (env MUSE_MODE):
  start    -> alur penuh: kirim OTP baru, tunggu otp2.txt, confirm.
  resume   -> pakai cookie/csrf dari state cache, langsung confirm OTP.
  complete -> pakai state, hanya ulang register-completion (ganti identitas).


Mode:
  MUSE_RESUME=1 -> pakai cookie/csrf dari state cache, langsung confirm OTP.
  default       -> alur penuh: kirim OTP baru, tunggu otp2.txt, confirm.

OTP diambil dari file otp2.txt di branch main (boleh base64 atau 6 digit polos).
Semua data sesi disimpan di /tmp/state, TIDAK di repo (repo publik).
"""
import base64, json, os, re, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from curl_cffi import CurlMime
from musepy.client import MuseClient, MuseError, BASE, HEADERS_JSON, HEADERS_GET, HEADERS_HTML

EMAIL = os.environ.get("MUSE_EMAIL", "raven112390@gmail.com")
DOB = os.environ.get("MUSE_DOB", "1997-06-12")
FIRST = os.environ.get("MUSE_FIRST", "Raven")
LAST = os.environ.get("MUSE_LAST", "Pratama")
STATE_DIR = "/tmp/state"
FP = os.environ.get("MUSE_FP", "chrome136")
MODE = os.environ.get("MUSE_MODE") or ("resume" if os.environ.get("MUSE_RESUME") == "1" else "start")

def LOG(msg):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STATE_DIR + "/debug2.log", "a") as f:
        f.write(time.strftime("[%H:%M:%S] ") + str(msg) + "\n")

def write(p, s):
    open(p, "w").write(s)

def save_state(c, tag):
    os.makedirs(STATE_DIR, exist_ok=True)
    data = {
        "cookies": [{"name": x.name, "value": x.value, "domain": x.domain, "path": x.path}
                    for x in c.s.cookies.jar],
        "csrf": getattr(c, "csrf", None),
        "email": EMAIL,
        "tag": tag,
    }
    with open(STATE_DIR + "/acc2_cookies.json", "w") as f:
        json.dump(data, f)
    LOG("state saved " + tag + " cookies=" + str(len(data["cookies"])))

def load_state(c):
    p = STATE_DIR + "/acc2_cookies.json"
    if not os.path.exists(p):
        raise MuseError("state cache kosong")
    d = json.load(open(p))
    ok = 0
    for ck in d.get("cookies") or []:
        name, val = ck.get("name"), ck.get("value")
        dom, pth = ck.get("domain") or "", ck.get("path") or "/"
        for fn in (
            lambda: c.s.cookies.set(name, val, domain=dom, path=pth),
            lambda: c.s.cookies.jar.set(name, val, dom, pth),
        ):
            try:
                fn()
                ok += 1
                break
            except Exception:
                continue
    c.csrf = d.get("csrf")
    LOG("state loaded cookies=" + str(ok) + " csrf=" + str(bool(c.csrf)))

def read_otp(path="otp2.txt"):
    try:
        subprocess.run(["git", "fetch", "--depth=1", "origin", "main"],
                       capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
        r = subprocess.run(["git", "show", "FETCH_HEAD:" + path],
                           capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        txt = r.stdout.strip()
    except Exception as e:
        LOG("read err " + type(e).__name__ + " " + str(e)[:100])
        return None
    try:
        dec = base64.b64decode(txt).decode().strip()
    except Exception:
        dec = ""
    for cand in (dec, txt):
        if re.fullmatch(r"\d{6}", cand or ""):
            return cand
    return None

def poll_otp(timeout=int(os.environ.get("MUSE_POLL", "1200")), path="otp2.txt"):
    start = time.time()
    n = 0
    while time.time() - start < timeout:
        n += 1
        code = read_otp(path)
        if code:
            LOG("GOT_OTP " + code)
            return code
        if n % 5 == 1:
            LOG("poll n=" + str(n))
        time.sleep(6)
    LOG("poll timeout")
    return None

def select_account(c, account_id):
    body = {"account_id": str(account_id), "remember_device": True,
            "supports_muse_link_transparency": True}
    r = c.s.post(BASE + "/api/auth/native/select-account", impersonate=c.fp,
                 headers=c._auth_headers(), data=json.dumps(body))
    LOG("select-account " + str(r.status_code) + " " + r.text[:300])
    return r

def finish(c, state):
    live = False
    for _ in range(3):
        t = c.accept_tos()
        LOG("tos " + str(t.status_code) + " " + t.text[:150])
        if t.status_code in (401, 403):
            c.open_home()
            try:
                c.restart(resume=True)
                LOG("csrf refresh di finish")
            except Exception as e:
                LOG("csrf refresh err " + str(e)[:100])
        live = c.is_live()
        LOG("live " + str(live))
        if live:
            break
        time.sleep(2)

    vm = None
    if live:
        try:
            vm = c.wake_vm()
            LOG("vm " + json.dumps(vm)[:300])
        except Exception as e:
            LOG("vm err " + str(e)[:200])
        try:
            c.stateful_sharing()
        except Exception as e:
            LOG("sharing err " + str(e)[:150])

    save_state(c, "final")
    write("result.txt", json.dumps({"email": EMAIL, "state": state, "live": live,
                                    "vm": vm, "at": time.strftime("%H:%M:%S")}))
    LOG("DONE live=" + str(live))

def summarize(r):
    """Ringkas body respons supaya aman ditaruh di log artifact (tanpa token)."""
    try:
        d = r.json() or {}
    except Exception:
        return r.text[:160]
    if isinstance(d, dict):
        keep = {k: v for k, v in d.items()
                if k in ("type", "title", "detail", "status", "registration_state",
                         "redirected", "url", "requires_name", "requiresName", "error")}
        return json.dumps(keep)[:400]
    return str(d)[:200]

def probe_state(c):
    """restart(resume) untuk baca state + versi TOS aktif tanpa membocorkan token."""
    out = {}
    r = c.s.post(BASE + "/api/auth/native/restart", impersonate=c.fp,
                 headers=c._h(HEADERS_JSON), data=json.dumps({"resume": True}))
    LOG("restart " + str(r.status_code))
    try:
        d = r.json() or {}
    except Exception:
        return out
    if d.get("csrf_token"):
        c.csrf = d["csrf_token"]
    out["keys"] = sorted(list(d.keys()))[:20]
    out["registration_state"] = d.get("registration_state")
    out["requires_name"] = d.get("requires_name", d.get("requiresName"))
    fs = d.get("flow_state")
    out["flow_state"] = fs if isinstance(fs, (str, int, bool, type(None))) else sorted(list(fs.keys()))[:12]
    tos = d.get("tos") or {}
    out["tos_version"] = tos.get("content_version") or tos.get("contentVersion")
    LOG("probe " + json.dumps(out)[:400])
    return out

def wait_code(c, total=int(os.environ.get("MUSE_POLL", "1200")), refresh_after=int(os.environ.get("MUSE_REFRESH", "420"))):
    """Tunggu otp2.txt. Kalau csrf mendekati kedaluwarsa, restart+send_otp ulang."""
    sent_at = time.time()
    start = time.time()
    n = 0
    while time.time() - start < total:
        n += 1
        code = read_otp()
        if code:
            LOG("GOT_OTP " + code + " (csrf umur " + str(int(time.time() - sent_at)) + "s)")
            return code
        if time.time() - sent_at > refresh_after:
            LOG("csrf mau basi, kirim ulang OTP + csrf baru")
            try:
                c.restart()
                c.send_otp(EMAIL)
                save_state(c, "otp_resent")
                sent_at = time.time()
                LOG("OTP ulang terkirim")
            except Exception as e:
                LOG("refresh err " + type(e).__name__ + " " + str(e)[:120])
        if n % 5 == 1:
            LOG("poll n=" + str(n))
        time.sleep(6)
    LOG("poll timeout")
    return None

def fetch_media(url, name):
    try:
        r = requests_get(url)
        if r.status_code != 200 or not r.content:
            LOG("media fetch " + name + " " + str(r.status_code))
            return None
        p = "/tmp/" + name
        open(p, "wb").write(r.content)
        LOG("media ok " + name + " bytes=" + str(len(r.content)))
        return p
    except Exception as e:
        LOG("media err " + name + " " + type(e).__name__ + " " + str(e)[:80])
        return None

def requests_get(url):
    from curl_cffi import requests as _r
    return _r.get(url, impersonate="chrome131", timeout=60)

def upload_one(c, att, path, kind, filename, ctype):
    """Coba beberapa bentuk multipart sampai salah satu diterima."""
    data = open(path, "rb").read()
    variants = [
        ("att+type", {"attempt_id": att, "upload_type": kind}),
        ("att+kind", {"attempt_id": att, "kind": kind}),
        ("typeonly", {"upload_type": kind}),
        ("att+type+attempt", {"attempt_id": att, "upload_type": kind, "attempt": att}),
    ]
    for label, fields in variants:
        mp = CurlMime()
        for k, v in fields.items():
            mp.addpart(k, data=str(v))
        mp.addpart("file", data=data, filename=filename, content_type=ctype)
        try:
            r = c.s.post(BASE + "/api/hatch/age-verification/upload", impersonate=c.fp,
                         headers=c._h(HEADERS_JSON), multipart=mp)
            LOG("up " + kind + " [" + label + "] " + str(r.status_code) + " " + r.text[:200])
            if r.status_code in (200, 201):
                return r
        except Exception as e:
            LOG("up " + kind + " [" + label + "] err " + type(e).__name__ + " " + str(e)[:80])
    return None

def age5(c):
    c.open_home()
    load_state(c)
    st = c.s.get(BASE + "/api/hatch/age-verification/status",
                 impersonate=c.fp, headers=c._h(HEADERS_GET))
    LOG("status " + str(st.status_code) + " " + st.text[:200])
    r = c.s.post(BASE + "/api/hatch/age-verification/start", impersonate=c.fp,
                 headers=c._auth_headers(), data=json.dumps({"method": "SELFIE"}))
    d = r.json() if r.status_code == 200 else {}
    att = (d or {}).get("attempt_id")
    LOG("start " + str(r.status_code) + " attempt=" + str(att)[:40] + " uploads=" + str((d or {}).get("uploads")))
    if not att:
        write("result.txt", "start gagal")
        return
    photo = fetch_media(os.environ.get("MUSE_PHOTO_URL", ""), "selfie_photo.jpg")
    video = fetch_media(os.environ.get("MUSE_VIDEO_URL", ""), "selfie_video.mp4")
    if photo:
        upload_one(c, att, photo, "SELFIE_PHOTO", "selfie.jpg", "image/jpeg")
    if video:
        upload_one(c, att, video, "SELFIE_VIDEO", "selfie.mp4", "video/mp4")
    for i in range(6):
        s2 = c.s.get(BASE + "/api/hatch/age-verification/status",
                     impersonate=c.fp, headers=c._h(HEADERS_GET))
        LOG("poll" + str(i) + " " + str(s2.status_code) + " " + s2.text[:220])
        try:
            js = s2.json() or {}
        except Exception:
            js = {}
        if js.get("state") not in (None, "REQUIRED", "PENDING", "PROCESSING"):
            break
        time.sleep(10)
    save_state(c, "age5")
    write("result.txt", json.dumps({"attempt": att, "last": s2.text[:200]}))
    LOG("AGE5 selesai")

def upload_one_placeholder():
    return None

def age_flow(c, resp):
    st = c.s.get(BASE + "/api/hatch/age-verification/status",
                 impersonate=c.fp, headers=c._h(HEADERS_GET))
    LOG("status " + str(st.status_code) + " " + st.text[:300])
    start_body = {"method": "SELFIE"}
    r = c.s.post(BASE + "/api/hatch/age-verification/start", impersonate=c.fp,
                 headers=c._auth_headers(), data=json.dumps(start_body))
    LOG("start " + str(r.status_code) + " " + r.text[:900])
    try:
        d = r.json() or {}
    except Exception:
        d = {}
    att = d.get("attempt_id") or d.get("attemptId") or d.get("id")
    LOG("attempt=" + str(att) + " keys=" + ",".join(sorted(d.keys()))[:200])
    photo = fetch_media(os.environ.get("MUSE_PHOTO_URL", ""), "selfie_photo.jpg")
    video = fetch_media(os.environ.get("MUSE_VIDEO_URL", ""), "selfie_video.mp4")
    cands = ["/api/hatch/age-verification/upload",
             "/api/hatch/age-verification/uploads",
             "/api/hatch/age-verification/attempt/" + str(att) + "/upload",
             "/api/hatch/age-verification/" + str(att) + "/upload"]
    if photo:
        for ep in cands:
            try:
                with open(photo, "rb") as fh:
                    data = fh.read()
                mp = CurlMime()
                mp.addpart("file", data=data, filename="selfie.jpg",
                           content_type="image/jpeg")
                up = c.s.post(BASE + ep, impersonate=c.fp, headers=c._h(HEADERS_JSON),
                              multipart=mp)
                LOG("upload " + ep + " " + str(up.status_code) + " " + up.text[:220])
                if up.status_code in (200, 201):
                    break
            except Exception as e:
                LOG("upload " + ep + " err " + type(e).__name__ + " " + str(e)[:80])
    st2 = c.s.get(BASE + "/api/hatch/age-verification/status",
                  impersonate=c.fp, headers=c._h(HEADERS_GET))
    LOG("status2 " + str(st2.status_code) + " " + st2.text[:300])
    save_state(c, "age_attempt")
    write("result.txt", json.dumps({"stage": "age_flow", "attempt": att,
                                    "photo": bool(photo), "video": bool(video),
                                    "status": st2.status_code}))
    LOG("AGEFLOW selesai")

def confirm_flow(c, code):
    """confirm OTP; kalau csrf/sesi basi, segarkan lewat restart(resume) lalu ulangi."""
    last = None
    for attempt in (1, 2, 3):
        try:
            return c.confirm_otp(code)
        except MuseError as e:
            msg = str(e)[:160]
            LOG("confirm attempt " + str(attempt) + " gagal: " + msg)
            last = e
            if "csrfFailed" in msg and MODE != "start":
                try:
                    c.restart(resume=True)
                    LOG("csrf disegarkan attempt " + str(attempt))
                except Exception as e2:
                    LOG("restart err " + str(e2)[:120])
                time.sleep(2 + attempt)
                continue
            break
    raise last

def post_completion(c, body):
    r = c.s.post(BASE + "/api/auth/native/register-completion", impersonate=c.fp,
                 headers=c._auth_headers(), data=json.dumps(body))
    LOG("completion " + json.dumps(body)[:160] + " -> " + str(r.status_code) + " " + summarize(r))
    return r

def try_completion(c, tos_ver, resp):
    """Coba beberapa bentuk body; berhenti di yang 200."""
    tos = {"tos_content_version": tos_ver} if tos_ver else {}
    variants = [
        {"date_of_birth": DOB, "first_name": FIRST, "last_name": LAST,
         "remember_device": True, **tos},
        {"date_of_birth": DOB, "remember_device": True, **tos},
        {"date_of_birth": "12/06/1997", "first_name": FIRST, "last_name": LAST,
         "remember_device": True, **tos},
    ]
    for i, body in enumerate(variants, 1):
        r = post_completion(c, body)
        if r.status_code == 200:
            LOG("REGISTERED on variant " + str(i))
            return r.json()
        time.sleep(2)
    raise MuseError("register-completion gagal di semua varian")

def after_otp(c, code):
    resp = confirm_flow(c, code)
    LOG("CONFIRM " + json.dumps(resp)[:600])
    save_state(c, "otp_confirmed")
    state = (resp or {}).get("registration_state", "")

    if state == "account_selection_required":
        accs = resp.get("accounts") or []
        LOG("accounts=" + json.dumps(accs)[:300])
        if accs:
            r = select_account(c, accs[0].get("account_id"))
            if r.status_code == 200:
                sel = r.json()
                state = (sel or {}).get("registration_state", "")
                save_state(c, "selected")
    elif state == "completion_required":
        tos = (resp or {}).get("tos") or {}
        ver = tos.get("contentVersion") or tos.get("content_version")
        LOG("confirm tos keys=" + ",".join(sorted(tos.keys()))[:120] + " ver=" + str(ver))
        try_completion(c, ver, resp)
        save_state(c, "registered")

    live = False
    finish(c, state)

# ---- probe4: cek status hatch akun 4 tanpa ubah apa pun -------------
def probe4(c):
    LOG("=== probe4 email=" + EMAIL)
    c.open_home()
    load_state(c)
    try:
        c.restart(resume=True)
        LOG("restart resume ok csrf=" + str(bool(c.csrf)))
    except Exception as e:
        LOG("restart err " + str(e)[:120])
    out = {}
    for name, url, hdrs in (
        ("invite", "/api/hatch/invite", c._h(HEADERS_GET)),
        ("invite_auth", "/api/hatch/invite", c._auth_headers()),
        ("age_status", "/api/hatch/age-verification/status", c._h(HEADERS_GET)),
        ("hatch_root", "/api/hatch/", c._h(HEADERS_GET)),
        ("me", "/api/hatch/me", c._h(HEADERS_GET)),
    ):
        try:
            r = c.s.get(BASE + url, impersonate=c.fp, headers=hdrs)
            LOG("GET " + name + " " + str(r.status_code) + " " + r.text[:220])
            out[name] = r.status_code
        except Exception as e:
            LOG("GET " + name + " err " + type(e).__name__ + ": " + str(e)[:100])
    for label, hdrs in (("plain", c._h(HEADERS_JSON)), ("auth", c._auth_headers())):
        try:
            r = c.s.post(BASE + "/api/hatch/accept-tos", impersonate=c.fp, headers=hdrs,
                         data=json.dumps({"saw_meta_ai_tos": False,
                                          "client_request_timestamp": str(int(time.time())),
                                          "entry_point": "web_onboarding_flow",
                                          "nux_type": "ROW",
                                          "disclosure_version": "HATCH_ROW_v0",
                                          "disclosure_text": DISCLOSURE_TEXT_JA}))
            LOG("tos[" + label + "] " + str(r.status_code) + " " + r.text[:200])
        except Exception as e:
            LOG("tos[" + label + "] err " + str(e)[:100])
    try:
        h = c.open_home()
        body = h.text
        LOG("home len=" + str(len(body)) + " waitlist=" + str("waitlist" in body.lower()) +
            " age=" + str("age" in body.lower()))
        for kw in ("waitlist", "not available", "age", "verify", "selfie", "hatch"):
            if kw in body.lower():
                LOG("home kw " + kw)
        open("/tmp/home4.html", "w").write(body[:200000])
        import shutil
        shutil.copy("/tmp/home4.html", "home4.html")
    except Exception as e:
        LOG("home err " + str(e)[:120])
    write("result.txt", json.dumps(out))
    LOG("probe4 selesai")

def probe5(c):
    """Baca status akun apa adanya: registration_state, account_status, teks halaman /."""
    import re as _re
    LOG("=== probe5 email=" + EMAIL)
    c.open_home()
    load_state(c)
    try:
        r = c.s.post(BASE + "/api/auth/native/restart", impersonate=c.fp,
                     headers=c._h(HEADERS_JSON), data=json.dumps({"resume": True}))
        d = r.json() or {}
        if d.get("csrf_token"):
            c.csrf = d["csrf_token"]
        accs = d.get("saved_accounts") or d.get("accounts") or []
        clean = []
        for a in accs:
            b = {k: v for k, v in a.items() if k != "profile_pic_url"}
            profs = b.get("profiles")
            if isinstance(profs, list):
                b["profiles"] = [{"platform": p.get("platform"), "name": p.get("display_name")}
                                 for p in profs if isinstance(p, dict)]
            clean.append(b)
        LOG("restart " + str(r.status_code) + " state=" + str(d.get("registration_state")) +
            " accounts=" + json.dumps(clean)[:900])
        LOG("restart keys=" + ",".join(sorted(d.keys()))[:400])
    except Exception as e:
        LOG("restart err " + type(e).__name__ + ": " + str(e)[:160])
    h = c.open_home()
    body = h.text
    open("home4.html", "w").write(body[:300000])
    txt = _re.sub(r"<script.*?</script>", " ", body, flags=_re.S)
    txt = _re.sub(r"<style.*?</style>", " ", txt, flags=_re.S)
    txt = _re.sub(r"<[^>]+>", " ", txt)
    txt = _re.sub(r"\s+", " ", txt)
    LOG("home text: " + txt[:1200])
    write("result.txt", json.dumps({"state": "probe5", "home_len": len(body)}))

def main():
    c = MuseClient(impersonate=FP, lang="ja")
    if MODE == "cek5":
        probe5(c)
        return

    if MODE == "cek4":
        probe4(c)
        return

    if MODE == "age5":
        LOG("=== acc3 AGE5 unggah email=" + EMAIL)
        age5(c)
        return

    if MODE == "age4":
        LOG("=== acc3 AGE4 email=" + EMAIL)
        c.open_home()
        load_state(c)
        try:
            t = c.accept_tos()
            LOG("accept_tos " + str(t.status_code) + " " + t.text[:200])
        except Exception as e:
            LOG("accept_tos err " + str(e)[:120])
        age_flow(c, None)
        return

    if MODE == "age3":
        LOG("=== acc3 AGE3 login+pilih akun email=" + EMAIL)
        c.open_home()
        c.restart()
        c.send_otp(EMAIL)
        LOG("OTP_SENT")
        save_state(c, "otp_sent")
        code = wait_code(c)
        if not code:
            write("result.txt", "otp_timeout")
            return
        resp = confirm_flow(c, code)
        st = (resp or {}).get("registration_state")
        LOG("LOGIN state=" + str(st) + " accounts=" + json.dumps((resp or {}).get("accounts") or [])[:300])
        if st == "account_selection_required":
            accs = (resp or {}).get("accounts") or []
            if accs:
                aid = accs[0].get("account_id")
                sr = select_account(c, aid)
                LOG("select " + str(sr.status_code) + " " + sr.text[:250])
        save_state(c, "logged_in3")
        age_flow(c, resp)
        return

    if MODE == "age2":
        LOG("=== acc3 AGE2 email=" + EMAIL)
        c.open_home()
        load_state(c)
        r = c.s.post(BASE + "/api/auth/native/restart", impersonate=c.fp,
                     headers=c._h(HEADERS_JSON), data=json.dumps({"resume": True}))
        try:
            d = r.json() or {}
        except Exception:
            d = {}
        if d.get("csrf_token"):
            c.csrf = d["csrf_token"]
        accs = d.get("saved_accounts") or []
        LOG("restart " + str(r.status_code) + " saved=" + json.dumps(accs)[:300])
        if accs:
            aid = (accs[0] or {}).get("account_id") or (accs[0] or {}).get("id")
            if aid:
                body = {"account_id": str(aid), "remember_device": True,
                        "supports_muse_link_transparency": True}
                sr = c.s.post(BASE + "/api/auth/native/select-account", impersonate=c.fp,
                              headers=c._auth_headers(), data=json.dumps(body))
                LOG("select-account " + str(sr.status_code) + " " + sr.text[:300])
                save_state(c, "selected2")
        age_flow(c, None)
        return

    if MODE == "agefull":
        LOG("=== acc3 AGEFULL email=" + EMAIL)
        c.open_home()
        c.restart()
        c.send_otp(EMAIL)
        LOG("OTP_SENT (login akun yang sudah ada)")
        save_state(c, "otp_sent")
        code = wait_code(c)
        if not code:
            write("result.txt", "otp_timeout")
            return
        resp = confirm_flow(c, code)
        LOG("LOGIN state=" + str((resp or {}).get("registration_state")))
        save_state(c, "logged_in")
        age_flow(c, resp)
        return

    if MODE == "jsdump2":
        LOG("=== jsdump2 cari chunk onboarding")
        import re as _re
        pages = ["/hatch", "/hatch/onboarding", "/onboarding/age-verification",
                 "/age-verification", "/verify-age", "/ntm", "/signup", "/welcome",
                 "/create", "/start", "/hatch/age-verification", "/?onboarding=age"]
        hits = []
        seen = set()
        for pg in pages:
            try:
                r = c.s.get(BASE + pg, impersonate=c.fp, headers=c._h(HEADERS_HTML), timeout=30)
            except Exception as e:
                LOG(pg + " err " + str(e)[:60])
                continue
            LOG(pg + " " + str(r.status_code) + " len=" + str(len(r.text)))
            if r.status_code != 200 or len(r.text) < 5000:
                continue
            for u in set(_re.findall(r"/_next/static/immutable/[A-Za-z0-9_./~-]+\.js", r.text)):
                if u in seen:
                    continue
                seen.add(u)
                try:
                    js = c.s.get(BASE + u, impersonate=c.fp, timeout=30).text
                except Exception:
                    continue
                for kw in ("age-verification", "age_verification", "SELFIE_VIDEO", "selfie"):
                    if kw in js and "verification" in js:
                        hits.append(u)
                        break
        LOG("pages scanned=" + str(len(pages)) + " chunks=" + str(len(seen)) + " hits=" + str(len(hits)))
        write("result.txt", "\n".join(sorted(set(hits)))[:4000] or "no hits")
        return

    if MODE == "jsdump":
        LOG("=== jsdump route chunks")
        mu = os.environ.get("MUSE_MEDIA_URL")
        if mu:
            for name in ("photo.jpg", "video.mp4"):
                try:
                    r = c.s.get(mu + name, impersonate=c.fp, timeout=30)
                    LOG("media " + name + " " + str(r.status_code) + " bytes=" + str(len(r.content)))
                except Exception as e:
                    LOG("media err " + name + " " + type(e).__name__ + " " + str(e)[:80])
        import re as _re
        found = []
        pages = ["/onboarding", "/", "/verify"]
        seen = set()
        for pg in pages:
            r = c.s.get(BASE + pg, impersonate=c.fp, headers=c._h(HEADERS_HTML))
            LOG(pg + " " + str(r.status_code) + " len=" + str(len(r.text)))
            for u in _re.findall(r"/_next/static/immutable/[A-Za-z0-9_./~-]+\.js", r.text):
                if u in seen:
                    continue
                seen.add(u)
                try:
                    js = c.s.get(BASE + u, impersonate=c.fp).text
                except Exception:
                    continue
                for kw in ("age-verification", "age_verification", "SELFIE_VIDEO"):
                    if kw in js:
                        found.append(u + " :: " + kw)
                        for m in _re.findall(r".{80}" + kw + r".{240}", js)[:3]:
                            found.append("   " + m.replace("\n", " ")[:320])
        LOG("chunks scanned=" + str(len(seen)) + " hits=" + str(len(found)))
        write("result.txt", "\n".join(found)[:6000] or "no hits")
        return

    if MODE == "age":
        LOG("=== acc3 AGE email=" + EMAIL)
        c.open_home()
        load_state(c)
        status = c.s.get(BASE + "/api/hatch/age-verification/status",
                         impersonate=c.fp, headers=c._h(HEADERS_GET))
        LOG("status " + str(status.status_code) + " " + status.text[:300])
        for body in ({}, {"method": "SELFIE"}, {"verification_method": "SELFIE"}):
            r = c.s.post(BASE + "/api/hatch/age-verification/start", impersonate=c.fp,
                         headers=c._auth_headers(), data=json.dumps(body))
            LOG("start " + json.dumps(body) + " -> " + str(r.status_code) + " " + r.text[:500])
            time.sleep(1)
        write("result.txt", "age probe selesai")
        return

    if MODE == "probe":
        LOG("=== acc3 PROBE email=" + EMAIL)
        c.open_home()
        load_state(c)
        try:
            c.restart(resume=True)
            LOG("csrf disegarkan")
        except Exception as e:
            LOG("restart err " + str(e)[:120])
        for ep in ("/api/hatch/invite", "/api/hatch/age-verification/status",
                   "/api/hatch/ccv-status", "/api/hatch/onboarding-status"):
            try:
                r = c.s.get(BASE + ep, impersonate=c.fp, headers=c._h(HEADERS_GET))
                LOG(ep + " " + str(r.status_code) + " " + r.text[:220])
            except Exception as e:
                LOG(ep + " err " + str(e)[:100])
        write("result.txt", "probe selesai")
        return

    if MODE == "activate":
        LOG("=== acc2 ACTIVATE email=" + EMAIL)
        c.open_home()
        load_state(c)
        try:
            c.restart(resume=True)
            LOG("csrf disegarkan")
        except Exception as e:
            LOG("restart err " + str(e)[:120])
        finish(c, "activate")
        return

    if MODE == "complete":
        LOG("=== acc2 COMPLETE email=" + EMAIL + " " + FIRST + " " + LAST + " " + DOB)
        c.open_home()
        load_state(c)
        info = probe_state(c)
        body = {"date_of_birth": DOB, "remember_device": True}
        if info.get("requires_name") in (True, "true"):
            body["first_name"] = FIRST
            body["last_name"] = LAST
        ver = info.get("tos_version")
        if ver:
            body["tos_content_version"] = ver
        LOG("completion body keys=" + ",".join(sorted(body.keys())))
        r = c.s.post(BASE + "/api/auth/native/register-completion", impersonate=c.fp,
                     headers=c._auth_headers(), data=json.dumps(body))
        LOG("completion " + str(r.status_code) + " " + summarize(r))
        if r.status_code != 200:
            write("result.txt", "completion " + str(r.status_code) + ": " + summarize(r))
            return
        save_state(c, "registered")
        finish(c, "completed")
        return
    if MODE == "resume":
        LOG("=== acc2 RESUME email=" + EMAIL)
        c.open_home()
        load_state(c)
        try:
            c.restart(resume=True)
        except Exception as e:
            LOG("restart err " + str(e)[:120])
        code = poll_otp()
        if not code:
            write("result.txt", "no_otp_in_repo")
            LOG("no otp in repo")
            return
        after_otp(c, code)
        return

    LOG("=== acc2 start email=" + EMAIL)
    c.open_home()
    LOG("open_home ok")
    c.restart()
    c.send_otp(EMAIL)
    LOG("OTP_SENT (menunggu otp2.txt)")
    save_state(c, "otp_sent")

    code = wait_code(c)
    if not code:
        write("result.txt", "otp_timeout")
        return
    after_otp(c, code)

try:
    main()
except Exception as e:
    LOG("ERR " + type(e).__name__ + " " + str(e)[:400])
    try:
        write("result.txt", "error: " + type(e).__name__ + ": " + str(e)[:300])
    except Exception:
        pass
finally:
    try:
        subprocess.run(["git", "config", "user.email", "actions@github.com"], check=True)
        subprocess.run(["git", "config", "user.name", "muse-bot"], check=True)
        if os.path.exists("otp2.txt"):
            subprocess.run(["git", "rm", "--cached", "-q", "otp2.txt"], check=False)
        subprocess.run(["git", "add", "result.txt"], check=True)
        subprocess.run(["git", "commit", "-m", "state: acc2", "--allow-empty"], check=True)
        subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"],
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        p = subprocess.run(["git", "push"], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        LOG("push rc=" + str(p.returncode))
    except Exception as e:
        LOG("commit err " + type(e).__name__ + " " + str(e)[:200])
