"""Bukti tim Muse: chief (Lico) + pekerja (Raven) lewat gateway.

Alur:
1. Login dua akun lewat OTP (kode dibaca dari otp1.txt / otp2.txt di repo).
2. Jalankan satu gateway muse2api per akun (port 18611 chief, 18612 pekerja).
3. Jalankan orchestrator: tujuan -> chief bagi tugas -> pekerja -> chief rangkum.
4. Tulis semuanya ke result.txt / team.log.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from musepy.client import BASE, MuseClient  # noqa: E402

LOG_PATH = "team.log"
REPO_TOKEN = os.environ.get("GITHUB_TOKEN")

ACCOUNTS = [
    {"tag": "lico", "email": "lico11190@gmail.com", "port": 18611, "role": "chief"},
    {"tag": "raven", "email": "raven112390@gmail.com", "port": 18612, "role": "worker"},
]

GOAL = ("Susun catatan singkat tentang tiga cara memperpanjang umur simpan udang hias "
        "saat dikirim ke pembeli. Cukup satu halaman, bahasa Indonesia.")


def log(msg):
    line = time.strftime("[%H:%M:%S] ") + str(msg)
    print(line, flush=True)
    with open(LOG_PATH, "a") as f:
        f.write(line + "\n")


def read_otp(path):
    try:
        subprocess.run(["git", "fetch", "--depth=1", "origin", "main"],
                       capture_output=True, text=True, timeout=40,
                       stdin=subprocess.DEVNULL)
        r = subprocess.run(["git", "show", "FETCH_HEAD:" + path],
                           capture_output=True, text=True, timeout=30,
                           stdin=subprocess.DEVNULL)
        text = (r.stdout or "").strip()
    except Exception as exc:  # noqa: BLE001
        log("otp read err " + type(exc).__name__)
        return None
    return text if re.fullmatch(r"\d{6}", text) else None


def login(email, tag, wait_seconds=1500):
    client = MuseClient(impersonate="chrome136", lang="ja")
    client.open_home()
    client.restart()
    client.send_otp(email)
    log(f"OTP_SENT {tag} {email}")

    code = None
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        code = read_otp(f"otp_{tag}.txt")
        if code:
            break
        time.sleep(8)
    if not code:
        log(f"OTP_TIMEOUT {tag}")
        return None, None

    resp = client.confirm_otp(code)
    state = (resp or {}).get("registration_state")
    log(f"{tag} state={state}")
    if state == "account_selection_required":
        accounts = (resp or {}).get("accounts") or []
        if accounts:
            body = {"account_id": str(accounts[0].get("account_id")),
                    "remember_device": True,
                    "supports_muse_link_transparency": True}
            r = client.s.post(BASE + "/api/auth/native/select-account",
                              impersonate=client.fp, headers=client._auth_headers(),
                              data=json.dumps(body))
            log(f"{tag} select={r.status_code}")

    jar = {}
    try:
        for ck in list(client.s.cookies.jar):
            if getattr(ck, "name", None) and getattr(ck, "value", None):
                jar[ck.name] = str(ck.value)
    except Exception as exc:  # noqa: BLE001
        log("jar err " + str(exc)[:120])
    log(f"{tag} cookies={len(jar)}")
    return client, jar


def http(method, url, payload=None, key=None, timeout=180):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def start_gateway(port, data_dir, admin_key, api_key):
    env = os.environ.copy()
    env.update({
        "MUSE2API_DRIVER": "protocol",
        "MUSE2API_HOST": "127.0.0.1",
        "MUSE2API_PORT": str(port),
        "MUSE2API_DATA_DIR": data_dir,
        "MUSE2API_ADMIN_KEY": admin_key,
        "MUSE2API_API_KEY": api_key,
        "MUSE2API_LOG_LEVEL": "INFO",
    })
    out = open(f"gateway_{port}.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "muse2api"], env=env,
                            stdout=out, stderr=subprocess.STDOUT)
    deadline = time.time() + 120
    while time.time() < deadline:
        try:
            st, _ = http("GET", f"http://127.0.0.1:{port}/healthz", timeout=5)
            if st == 200:
                return proc
        except Exception:
            pass
        time.sleep(2)
    return None


def main():
    log("=== team proof ===")
    procs = []
    keys = {}
    for acc in ACCOUNTS:
        client, jar = login(acc["email"], acc["tag"])
        if not jar or "hatch_sess" not in jar:
            log("LOGIN_FAILED " + acc["tag"])
            write_result("gagal login " + acc["tag"])
            return 1
        data_dir = f"/tmp/gw-{acc['tag']}"
        shutil.rmtree(data_dir, ignore_errors=True)
        admin_key = "adm-" + acc["tag"]
        api_key = "key-" + acc["tag"]
        proc = start_gateway(acc["port"], data_dir, admin_key, api_key)
        if not proc:
            log("GATEWAY_DEAD " + acc["tag"])
            write_result("gateway mati " + acc["tag"])
            return 1
        procs.append(proc)
        st, body = http("POST", f"http://127.0.0.1:{acc['port']}/admin/accounts",
                        {"label": acc["tag"], "cookies": jar}, key=admin_key)
        log(f"{acc['tag']} add={st} {body[:120]}")
        keys[acc["tag"]] = api_key

    env = os.environ.copy()
    env.update({
        "CHIEF_URL": "http://127.0.0.1:18611/v1",
        "CHIEF_KEY": keys["lico"],
        "MAX_TURNS": "2",
        "WORKERS": json.dumps([{"name": "raven",
                                "url": "http://127.0.0.1:18612/v1",
                                "key": keys["raven"]}]),
    })
    log("orchestrator start")
    try:
        r = subprocess.run([sys.executable, "orchestrator.py", GOAL], env=env,
                           capture_output=True, text=True, timeout=1500)
        log("orch rc=" + str(r.returncode))
        log("orch stderr: " + (r.stderr or "").strip()[:1200])
        write_result((r.stdout or "").strip() or "(kosong)")
    except subprocess.TimeoutExpired:
        log("orch timeout")
        write_result("orkestrator timeout")
    finally:
        for p in procs:
            p.terminate()
    return 0


def write_result(text):
    with open("result.txt", "w") as f:
        f.write(text[:8000])


def push():
    try:
        subprocess.run(["git", "config", "user.email", "actions@github.com"], check=True)
        subprocess.run(["git", "config", "user.name", "muse-bot"], check=True)
        subprocess.run(["git", "add", "result.txt", "team.log"], check=True)
        subprocess.run(["git", "commit", "-m", "state: team proof", "--allow-empty"],
                       check=True)
        subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"],
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        p = subprocess.run(["git", "push"], capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
        log("push rc=" + str(p.returncode))
    except Exception as exc:  # noqa: BLE001
        log("push err " + str(exc)[:160])


if __name__ == "__main__":
    open(LOG_PATH, "w").close()
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        log("FATAL " + type(exc).__name__ + ": " + str(exc)[:250])
        write_result("fatal: " + type(exc).__name__ + ": " + str(exc)[:200])
    finally:
        push()
