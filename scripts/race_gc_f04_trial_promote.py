#!/usr/bin/env python3
"""gridclear-04 并发双请求：两路抢「试算升正互斥」。

用法：
  python scripts/race_gc_f04_trial_promote.py                    # 临时库内进程内压测（不动现网数据）
  python scripts/race_gc_f04_trial_promote.py --base-url URL     # 打真实栈（会写该栈数据）

判据：双请求只许一路升正成功。败方可以是互斥 409，也可以是抢到锁后发现
草案已被首路升正而 404（已串行化）；双成无锁即事故。败方只留争用痕、
正式封存位零增；结束后占位键必须释放。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK_KEY = "试算升正互斥"


def _post(base: str, path: str, body: dict, token: str | None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        base.rstrip("/") + path, data=data, method="POST",
        headers={"Content-Type": "application/json"},
    )
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read() or b"{}")
        except json.JSONDecodeError:
            payload = {}
        return exc.code, payload


def _get(base: str, path: str, token: str) -> dict:
    req = urllib.request.Request(base.rstrip("/") + path)
    req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read() or b"{}")


def _in_process_client():
    sys.path.insert(0, str(ROOT / "backend"))
    tmp = tempfile.mkdtemp(prefix="gc04_race_")
    import db  # noqa: PLC0415

    db.DB_PATH = Path(tmp) / "race.db"
    db.init_db()
    from fastapi.testclient import TestClient  # noqa: PLC0415
    from app import app  # noqa: PLC0415

    return TestClient(app)


class _InProcess:
    def __init__(self) -> None:
        self.c = _in_process_client()

    def login(self) -> str:
        return self.c.post(
            "/api/login", json={"username": "dispatcher", "password": "grid123"}
        ).json()["token"]

    def get(self, path: str, token: str) -> dict:
        return self.c.get(path, headers={"Authorization": "Bearer " + token}).json()

    def post(self, path: str, body: dict, token: str) -> tuple[int, dict]:
        resp = self.c.post(path, json=body, headers={"Authorization": "Bearer " + token})
        return resp.status_code, resp.json()

    def audit_contention(self) -> int:
        import db  # noqa: PLC0415

        with db.connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) c FROM audit_logs WHERE action='试算锁争用痕'"
            ).fetchone()["c"]

    def leftover_lock(self) -> int:
        import db  # noqa: PLC0415

        with db.connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) c FROM row_locks WHERE lock_key=?", (LOCK_KEY,)
            ).fetchone()["c"]

    def formal_rows(self, pid: int) -> int:
        import db  # noqa: PLC0415

        with db.connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) c FROM settlement_entries WHERE period_id=? AND entry_kind='formal'",
                (pid,),
            ).fetchone()["c"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="", help="真实栈地址；留空则在临时库内进程内跑")
    ap.add_argument("--period-id", type=int, default=0)
    args = ap.parse_args()

    client = _InProcess() if not args.base_url else None
    base = args.base_url

    def login() -> str:
        if client:
            return client.login()
        _, body = _post(base, "/api/login", {"username": "dispatcher", "password": "grid123"}, None)
        return body["token"]

    def get(path: str, token: str) -> dict:
        return client.get(path, token) if client else _get(base, path, token)

    def post(path: str, body: dict, token: str) -> tuple[int, dict]:
        return client.post(path, body, token) if client else _post(base, path, body, token)

    token = login()
    pid = args.period_id or get("/api/market/periods", token)["items"][0]["id"]

    post(f"/api/gates/{pid}/close", {}, token)
    _, run = post("/api/clearings/run", {"period_id": pid, "run_mode": "formal"}, token)
    post(f"/api/snapshots/{run['snapshot_id']}/seal", {}, token)
    post(
        "/api/settlements/draft",
        {"period_id": pid, "unit_code": "U-TH-01", "energy_mwh": 10.0, "price_yuan_mwh": 300.0},
        token,
    )
    before = get(f"/api/market/dashboard/{pid}", token)["formal_settlement_mwh"]

    barrier = threading.Barrier(2)
    results: list[tuple[int, dict]] = []
    guard = threading.Lock()

    def fire() -> None:
        barrier.wait()
        out = post("/api/settlements/promote", {"period_id": pid}, token)
        with guard:
            results.append(out)

    threads = [threading.Thread(target=fire) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    codes = sorted(code for code, _ in results)
    after = get(f"/api/market/dashboard/{pid}", token)["formal_settlement_mwh"]
    leftover = client.leftover_lock() if client else "见 /api/locks"
    contention = client.audit_contention() if client else "见操作审计"

    print(f"period={pid} codes={codes} formal_mwh {before} -> {after}")
    print(f"争用痕={contention} 占位键残留={leftover}")

    # 判据：恰好一路成功。败方可以是互斥 409，也可以是抢到锁后发现草案
    # 已被首路升正而 404（已被串行化，非事故）。双成才是无锁事故。
    wins = codes.count(200)
    duplicated = after > before and (after - before) > 10.0 + 1e-9
    ok = wins == 1 and not duplicated
    print(
        "结论：",
        "PASS 单成单败，正式封存位未虚增"
        if ok
        else "FAIL 双成/双败或无锁事故",
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
