"""Chief + workers di atas muse2api.

Satu gateway muse2api per akun Muse (satu akun per instance, supaya routing
tidak acak). Chief menerima tujuan dari Dian, memecah jadi tugas, tiap tugas
dikirim ke satu pekerja, hasilnya dikembalikan ke chief untuk dinilai.

Pemakaian:
    python orchestrator.py "tujuan yang mau dikerjakan"

Konfigurasi lewat env:
    CHIEF_URL   http://127.0.0.1:18611/v1   (gateway akun chief, Lico)
    CHIEF_KEY   kunci API gateway chief
    WORKERS     JSON [{"name":"raven","url":"http://127.0.0.1:18612/v1","key":"..."}, ...]
    MAX_TURNS   batas putaran revisi chief (default 2)
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request

CHIEF_SYSTEM = """Kamu chief of staff. Tugasmu mengatur pekerja, bukan mengerjakan semuanya sendiri.

Aturan keluaran:
1. Untuk membagi tugas, balas HANYA satu blok JSON:
   {"tasks": [{"worker": "<nama pekerja>", "instruction": "<perintah jelas dan mandiri>"}]}
   Tiap perintah harus bisa dijalankan pekerja tanpa melihat percakapan ini.
2. Untuk jawaban akhir ke Dian, balas HANYA satu blok JSON:
   {"final": "<jawaban lengkap untuk Dian>"}
Tidak ada teks lain di luar blok JSON itu."""

WORKER_SYSTEM = """Kamu pekerja. Kerjakan perintah yang diberikan sepenuhnya, lalu balas
hasil akhirnya saja, tanpa pembuka dan tanpa menanyakan balik."""

def _objects(text: str):
    """Yield setiap objek JSON seimbang di dalam teks, dari kurung kurawal pertama."""
    start = None
    depth = 0
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth:
                depth -= 1
                if depth == 0 and start is not None:
                    yield text[start:i + 1]
                    start = None


def chat(base: str, key: str, messages: list[dict], timeout: int = 300) -> str:
    payload = {"model": "muse-chat", "messages": messages, "stream": False}
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions",
                                 data=json.dumps(payload).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + key)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = json.loads(r.read().decode("utf-8", "replace"))
    return (body.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""


def parse_json(text: str, key: str) -> dict | None:
    for chunk in _objects(text):
        try:
            data = json.loads(chunk)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and key in data:
            return data
    # fallback: blok ``` ... ``` yang isinya JSON
    for block in re.findall(r"```(?:json)?\s*(.*?)```", text, re.S):
        for chunk in _objects(block):
            try:
                data = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict) and key in data:
                return data
    return None


def main() -> int:
    if len(sys.argv) < 2:
        print("pakai: python orchestrator.py \"tujuan\"", file=sys.stderr)
        return 2
    goal = " ".join(sys.argv[1:]).strip()
    chief_url = os.environ.get("CHIEF_URL", "http://127.0.0.1:18611/v1")
    chief_key = os.environ.get("CHIEF_KEY", "")
    workers = json.loads(os.environ.get("WORKERS", "[]"))
    max_turns = int(os.environ.get("MAX_TURNS", "2"))
    if not workers:
        print("WORKERS kosong: tidak ada pekerja.", file=sys.stderr)
        return 2

    roster = "\n".join("- " + w["name"] for w in workers)
    history = [{"role": "system", "content": CHIEF_SYSTEM},
               {"role": "user", "content": f"Tujuan dari Dian: {goal}\n\nPekerja yang tersedia:\n{roster}"}]

    for turn in range(1, max_turns + 2):
        reply = chat(chief_url, chief_key, history)
        history.append({"role": "assistant", "content": reply})

        final = parse_json(reply, "final")
        if final:
            print(final["final"].strip())
            return 0

        plan = parse_json(reply, "tasks")
        if not plan:
            print("chief tidak mengirim rencana yang bisa dibaca. Balasan mentah:\n" + reply[:800],
                  file=sys.stderr)
            return 1

        tasks = plan.get("tasks") or []
        print(f"[chief] {len(tasks)} tugas", file=sys.stderr)
        results = []
        for i, task in enumerate(tasks, 1):
            name = task.get("worker")
            instruction = task.get("instruction", "").strip()
            worker = next((w for w in workers if w["name"] == name), workers[0])
            print(f"  [{i}/{len(tasks)}] -> {worker['name']}", file=sys.stderr)
            try:
                out = chat(worker["url"], worker["key"],
                           [{"role": "system", "content": WORKER_SYSTEM},
                            {"role": "user", "content": instruction}])
            except urllib.error.HTTPError as exc:
                out = f"GAGAL ({exc.code}): {exc.read().decode('utf-8', 'replace')[:200]}"
            except Exception as exc:  # noqa: BLE001
                out = f"GAGAL ({type(exc).__name__}): {exc}"
            results.append({"worker": worker["name"], "instruction": instruction,
                            "result": out.strip()})

        if turn > max_turns:
            print("chief belum memberi jawaban akhir setelah batas putaran. Hasil pekerja:")
            print(json.dumps(results, ensure_ascii=False, indent=2))
            return 1

        history.append({"role": "user", "content":
                        "Hasil pekerja:\n" + json.dumps(results, ensure_ascii=False, indent=2)
                        + "\n\nNilai hasil ini. Kalau sudah cukup, balas {\"final\": ...}. "
                          "Kalau perlu perbaikan, balas {\"tasks\": [...]} lagi."})

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
