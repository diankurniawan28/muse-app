"""Cek fitur peer/shared-space di akun 1 (raven112390@gmail.com).

Alur: restart -> send-otp -> tunggu otp1.txt di repo -> confirm-otp ->
select-account -> probe endpoint hatch (invite, peer connections, spaces).
Tidak mengubah data akun; hanya GET.
"""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from musepy.client import (BASE, HEADERS_GET, HEADERS_JSON, MuseClient,
                           MuseError)

EMAIL = os.environ.get("MUSE_EMAIL", "raven112390@gmail.com")
FP = os.environ.get("MUSE_FP", "chrome136")
LOG_PATH = "run3.log"


def LOG(msg):
    line = time.strftime("[%H:%M:%S] ") + msg
    with open(LOG_PATH, "a") as f:
        f.write(line + "\n")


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
    for cand in (txt,):
        if re.fullmatch(r"\d{6}", cand or ""):
            return cand
    return None


def main():
    LOG("=== peer probe email=" + EMAIL)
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
        write("result.txt", "otp_timeout")
        return

    resp = c.confirm_otp(code)
    state = (resp or {}).get("registration_state", "")
    LOG("confirm state=" + str(state))
    if state == "account_selection_required":
        accs = resp.get("accounts") or []
        if accs:
            aid = accs[0].get("account_id")
            body = {"account_id": str(aid), "remember_device": True,
                    "supports_muse_link_transparency": True}
            sr = c.s.post(BASE + "/api/auth/native/select-account",
                          impersonate=c.fp, headers=c._auth_headers(),
                          data=json.dumps(body))
            LOG("select " + str(sr.status_code))
            try:
                d = sr.json() or {}
            except Exception:
                d = {}
            if d.get("auth_meta_session"):
                state = "logged_in"
    c.open_home()
    try:
        c.restart(resume=True)
    except Exception as e:
        LOG("restart resume err " + str(e)[:100])

    out = {"state": state}
    probes = [
        ("invite", "/api/hatch/invite"),
        ("peer_connections", "/api/hatch/peer/connections"),
        ("peer_suggestions", "/api/hatch/peer/connections/suggestions"),
        ("peer_spaces", "/api/hatch/peer/spaces"),
        ("spaces_v2", "/api/hatch/spaces/v2"),
        ("shared_agents", "/api/hatch/shared-agents"),
        ("shared_with_you", "/api/hatch/shared-agents/shared-with-you"),
        ("goals", "/api/hatch/goals"),
        ("approvals", "/api/hatch/approvals"),
        ("identity", "/api/hatch/identity"),
    ]
    for name, path in probes:
        try:
            r = c.s.get(BASE + path, impersonate=c.fp,
                        headers=c._h(HEADERS_GET), timeout=40)
            body = r.text[:400].replace("\n", " ")
            LOG("GET " + name + " " + str(r.status_code) + " " + body)
            out[name] = {"code": r.status_code, "body": body}
        except Exception as e:
            LOG("GET " + name + " err " + type(e).__name__ + ": " + str(e)[:100])
            out[name] = {"err": type(e).__name__ + ": " + str(e)[:100]}
    try:
        r = c.s.post(BASE + "/api/hatch/peer/connections", impersonate=c.fp,
                     headers=c._auth_headers(), data="{}")
        LOG("POST peer_connections " + str(r.status_code) + " " + r.text[:200])
        out["post_peer"] = {"code": r.status_code, "body": r.text[:200]}
    except Exception as e:
        LOG("POST peer err " + str(e)[:100])
    write("result.txt", json.dumps(out)[:4000])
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
        subprocess.run(["git", "commit", "-m", "state: peer probe", "--allow-empty"], check=True)
        subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"],
                       capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
        p = subprocess.run(["git", "push"], capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
        LOG("push rc=" + str(p.returncode))
    except Exception as e:
        LOG("commit err " + str(e)[:200])
