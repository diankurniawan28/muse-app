"""Bukti konsep: muse2api driver protokol + akun 1, satu putaran chat.

Alur: login OTP (musepy) -> kumpulkan cookie -> jalankan gateway muse2api
di 127.0.0.1:18610 (driver=protocol) -> daftarkan akun -> satu
/v1/chat/completions -> simpan jawaban ke result.txt.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from musepy.client import BASE, MuseClient  # noqa: E402

EMAIL = os.environ.get("MUSE_EMAIL", "raven112390@gmail.com")
FP = os.environ.get("MUSE_FP", "chrome136")
ADMIN_KEY = "localadminkey"
API_KEY = "localtestkey"
GW = "http://127.0.0.1:18610"
LOG_PATH = "run5.log"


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
    return txt if re.fullmatch(r"\d{6}", txt or "") else None


def login():
    c = MuseClient(impersonate=FP, lang="ja")
    c.open_home()
    c.restart()
    c.send_otp(EMAIL)
    LOG("OTP_SENT")
    start = time.time()
    code = None
    while time.time() - start < 1200:
        code = read_code()
        if code:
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
            r = c.s.post(BASE + "/api/auth/native/select-account",
                         impersonate=c.fp, headers=c._auth_headers(),
                         data=json.dumps(body))
            LOG("select " + str(r.status_code))
    return c


def jar_dict(c):
    out = {}
    try:
        items = list(c.s.cookies.jar)
    except Exception:
        items = []
    for ck in items:
        name = getattr(ck, "name", None)
        value = getattr(ck, "value", None)
        if name and value:
            out[name] = str(value)
    return out


def http(method, url, payload=None, key=None, timeout=240):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def wait_gw(seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        try:
            st, _ = http("GET", GW + "/healthz", timeout=5)
            if st == 200:
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def main():
    LOG("=== gateway proof email=" + EMAIL)
    c = login()
    if not c:
        write("result.txt", "otp_timeout")
        return
    cookies = jar_dict(c)
    LOG("cookies=" + str(len(cookies)) + " keys=" + ",".join(sorted(cookies))[:200])
    write("cookies_meta.json", json.dumps({"count": len(cookies),
                                           "names": sorted(cookies)}))

    env = os.environ.copy()
    env.update({
        "MUSE2API_DRIVER": "protocol",
        "MUSE2API_HOST": "127.0.0.1",
        "MUSE2API_PORT": "18610",
        "MUSE2API_DATA_DIR": "/tmp/gwdata",
        "MUSE2API_ADMIN_KEY": ADMIN_KEY,
        "MUSE2API_API_KEY": API_KEY,
        "MUSE2API_LOG_LEVEL": "INFO",
    })
    gwlog = open("gateway.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "muse2api"], env=env,
                            stdout=gwlog, stderr=subprocess.STDOUT)
    try:
        if not wait_gw():
            write("result.txt", "gateway tidak hidup")
            LOG("gateway dead")
            return
        LOG("gateway up")

        st, body = http("POST", GW + "/admin/accounts",
                        {"label": "acc1", "cookies": cookies}, key=ADMIN_KEY)
        LOG("add account " + str(st) + " " + body[:300])
        st, body = http("GET", GW + "/admin/accounts", key=ADMIN_KEY)
        LOG("accounts " + str(st) + " " + body[:600])

        st, body = http("POST", GW + "/v1/chat/completions", {
            "model": "muse-chat",
            "messages": [{"role": "user",
                          "content": "Balas tepat satu kalimat singkat: halo dari gateway."}],
            "stream": False,
        }, key=API_KEY)
        LOG("chat " + str(st))
        write("result.txt", body[:4000])
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:600]
        LOG("HTTPError " + str(e.code) + " " + detail)
        write("result.txt", "HTTPError %s: %s" % (e.code, detail))
    except Exception as e:
        LOG("ERR " + type(e).__name__ + ": " + str(e)[:300])
        write("result.txt", "error: " + type(e).__name__ + ": " + str(e)[:300])
    finally:
        proc.terminate()
        gwlog.close()


try:
    main()
except Exception as e:
    LOG("FATAL " + type(e).__name__ + ": " + str(e)[:300])
    try:
        write("result.txt", "fatal: " + type(e).__name__ + ": " + str(e)[:200])
    except Exception:
        pass
finally:
    try:
        subprocess.run(["git", "config", "user.email", "actions@github.com"], check=True)
        subprocess.run(["git", "config", "user.name", "muse-bot"], check=True)
        for f in ("otp1.txt",):
            if os.path.exists(f):
                subprocess.run(["git", "rm", "--cached", "-q", f], check=False)
        subprocess.run(["git", "add", "result.txt"], check=True)
        subprocess.run(["git", "commit", "-m", "state: gw proof", "--allow-empty"], check=True)
        subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"],
                       capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
        p = subprocess.run(["git", "push"], capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
        LOG("push rc=" + str(p.returncode))
    except Exception as e:
        LOG("commit err " + str(e)[:200])
