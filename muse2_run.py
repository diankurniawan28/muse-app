"""Pendaftaran akun Muse kedua (protocol-only, tanpa browser).

OTP diambil dari file otp2.txt di branch main (boleh base64 atau 6 digit polos).
Semua data sesi disimpan di /tmp/state, TIDAK di repo (repo publik).
"""
import base64, json, os, re, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from musepy.client import MuseClient, MuseError, BASE

EMAIL = os.environ.get("MUSE_EMAIL", "raven112390@gmail.com")
DOB = os.environ.get("MUSE_DOB", "1995-01-15")
FIRST = os.environ.get("MUSE_FIRST", "Dian")
LAST = os.environ.get("MUSE_LAST", "Kurniawan")
STATE_DIR = "/tmp/state"


def LOG(msg):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STATE_DIR + "/debug2.log", "a") as f:
        f.write(time.strftime("[%H:%M:%S] ") + str(msg) + "\n")


def write(p, s):
    open(p, "w").write(s)


def save_state(c, tag):
    """Simpan cookies ke /tmp/state saja (nanti di-cache Actions, bukan di repo)."""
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


def poll_otp(timeout=600, path="otp2.txt"):
    start = time.time()
    n = 0
    while time.time() - start < timeout:
        n += 1
        try:
            subprocess.run(["git", "fetch", "--depth=1", "origin", "main"],
                           capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
            r = subprocess.run(["git", "show", "FETCH_HEAD:" + path],
                               capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            txt = r.stdout.strip()
            try:
                dec = base64.b64decode(txt).decode().strip()
            except Exception:
                dec = txt
            if n % 5 == 1:
                LOG("poll n=" + str(n) + " raw=" + repr(txt[:40]))
            for cand in (dec, txt):
                if re.fullmatch(r"\d{6}", cand or ""):
                    LOG("GOT_OTP " + cand)
                    return cand
        except Exception as e:
            LOG("poll err n=" + str(n) + " " + type(e).__name__ + " " + str(e)[:100])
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


def main():
    LOG("=== acc2 start email=" + EMAIL)
    c = MuseClient(impersonate="chrome131", lang="ja")
    c.open_home()
    LOG("open_home ok")
    c.restart()
    c.send_otp(EMAIL)
    LOG("OTP_SENT (menunggu otp2.txt)")
    save_state(c, "otp_sent")

    code = poll_otp()
    if not code:
        write("result.txt", "otp_timeout")
        return

    resp = c.confirm_otp(code)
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
        c.register_completion(DOB, FIRST, LAST)
        LOG("REGISTERED")
        save_state(c, "registered")

    live = False
    for _ in range(3):
        t = c.accept_tos()
        LOG("tos " + str(t.status_code) + " " + t.text[:150])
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


try:
    main()
except Exception as e:
    LOG("ERR " + type(e).__name__ + " " + str(e)[:400])
    try:
        write("result.txt", "error: " + type(e).__name__ + ": " + str(e)[:300])
    except Exception:
        pass
finally:
    # commit hasil (tanpa cookie) supaya bisa dibaca dari luar
    try:
        subprocess.run(["git", "config", "user.email", "actions@github.com"], check=True)
        subprocess.run(["git", "config", "user.name", "muse-bot"], check=True)
        subprocess.run(["git", "add", "result.txt"], check=True)
        subprocess.run(["git", "rm", "--cached", "-q", "otp2.txt"], check=True)
        subprocess.run(["git", "commit", "-m", "state: acc2", "--allow-empty"], check=True)
        subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"],
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        p = subprocess.run(["git", "push"], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        LOG("push rc=" + str(p.returncode))
    except Exception as e:
        LOG("commit err " + type(e).__name__ + " " + str(e)[:200])
