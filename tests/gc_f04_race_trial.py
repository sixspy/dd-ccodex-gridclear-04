"""gridclear-04 争用失败测：两路抢「试算升正互斥」，双成无锁即判事故。"""
from __future__ import annotations

import threading

import db

LOCK_KEY = "试算升正互斥"
P6_PRESSURE_TARGET = 120  # P6 压迫目标须大于 110


def _prepare_promotable(client, auth_headers, pid: int | None = None) -> dict:
    if pid is None:
        periods = client.get("/api/market/periods", headers=auth_headers).json()["items"]
        pid = periods[0]["id"]
    client.post(f"/api/gates/{pid}/close", headers=auth_headers)
    run = client.post(
        "/api/clearings/run",
        headers=auth_headers,
        json={"period_id": pid, "run_mode": "formal"},
    ).json()
    client.post(f"/api/snapshots/{run['snapshot_id']}/seal", headers=auth_headers)
    _seed_draft(client, auth_headers, pid)
    return {"period_id": pid, "snapshot_id": run["snapshot_id"]}


def _seed_draft(client, auth_headers, pid: int, unit: str = "U-TH-01") -> int:
    with db.connect() as conn:
        # 同一机组只保留一条草案，压迫多轮时复位为 draft 以便持续命中写口
        conn.execute(
            """UPDATE settlement_entries SET entry_kind='draft', snapshot_id=NULL
               WHERE period_id=? AND unit_code=? AND entry_kind='formal'""",
            (pid, unit),
        )
        existing = conn.execute(
            """SELECT id FROM settlement_entries
               WHERE period_id=? AND unit_code=? AND entry_kind='draft'""",
            (pid, unit),
        ).fetchone()
        if existing:
            conn.commit()
            return existing["id"]
        cur = conn.execute(
            """INSERT INTO settlement_entries(period_id,unit_code,energy_mwh,price_yuan_mwh,
               amount_yuan,entry_kind,snapshot_id,created_at,created_by)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (pid, unit, 10.0, 300.0, 3000.0, "draft", None, db.now_iso(), "dispatcher"),
        )
        conn.commit()
        return cur.lastrowid


def _rush(client, auth_headers, pid: int, n: int) -> list[int]:
    barrier = threading.Barrier(n)
    codes: list[int] = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        resp = client.post(
            "/api/settlements/promote", headers=auth_headers, json={"period_id": pid}
        )
        with lock:
            codes.append(resp.status_code)

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return codes


def _trial_or_formal_rows() -> dict:
    with db.connect() as conn:
        return {
            "formal": conn.execute(
                "SELECT COUNT(*) c FROM settlement_entries WHERE entry_kind='formal'"
            ).fetchone()["c"],
            "contention": conn.execute(
                "SELECT COUNT(*) c FROM audit_logs WHERE action='试算锁争用痕'"
            ).fetchone()["c"],
        }


def test_two_paths_racing_trial_promote_never_double_write(client, auth_headers):
    ctx = _prepare_promotable(client, auth_headers)
    codes = _rush(client, auth_headers, ctx["period_id"], 2)

    # 两路抢同一互斥：双成即等于无锁事故
    assert codes.count(200) <= 1, f"双成无锁事故: {codes}"
    with db.connect() as conn:
        formal = conn.execute(
            "SELECT COUNT(*) c FROM settlement_entries WHERE period_id=? AND entry_kind='formal'",
            (ctx["period_id"],),
        ).fetchone()["c"]
        leaks = conn.execute(
            "SELECT COUNT(*) c FROM settlement_entries WHERE period_id=? AND snapshot_id IS NULL",
            (ctx["period_id"],),
        ).fetchone()["c"]
        leftover = conn.execute(
            "SELECT COUNT(*) c FROM row_locks WHERE lock_key=?", (LOCK_KEY,)
        ).fetchone()["c"]
    assert formal <= 1
    assert leaks == 0, "正式封存位不得出现无快照归属的假正"
    assert leftover == 0, "争用后须释放互斥占位键"


def test_contended_mutex_loser_records_trace_and_writes_nothing(client, auth_headers):
    ctx = _prepare_promotable(client, auth_headers)
    # 预置占位键，模拟另一路已持有「试算升正互斥」
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO row_locks(lock_key,holder,acquired_at,ttl_seconds)
               VALUES (?,?,?,?)""",
            (LOCK_KEY, "other-shift", db.now_iso(), 300),
        )
        conn.commit()
    before = _trial_or_formal_rows()["formal"]

    codes = _rush(client, auth_headers, ctx["period_id"], 2)
    assert codes == [409, 409], codes

    rows = _trial_or_formal_rows()
    assert rows["formal"] == before, "败方禁写正式封存位"
    assert rows["contention"] == 2, "败方须各留一条试算锁争用痕"

    with db.connect() as conn:
        still_draft = conn.execute(
            """SELECT COUNT(*) c FROM settlement_entries
               WHERE period_id=? AND unit_code='U-TH-01' AND entry_kind='draft'""",
            (ctx["period_id"],),
        ).fetchone()["c"]
    assert still_draft == 1

    # 清走占位键后正常升正可恢复
    with db.connect() as conn:
        conn.execute("DELETE FROM row_locks WHERE lock_key=?", (LOCK_KEY,))
        conn.commit()
    ok = client.post(
        "/api/settlements/promote", headers=auth_headers, json={"period_id": ctx["period_id"]}
    )
    assert ok.status_code == 200
    assert ok.json()["promoted"] == 1


def test_p6_pressure_above_110_no_double_success(client, auth_headers):
    assert P6_PRESSURE_TARGET > 110
    periods = client.get("/api/market/periods", headers=auth_headers).json()["items"]
    pid = periods[0]["id"]
    ctx = _prepare_promotable(client, auth_headers, pid)

    double_success_rounds = 0
    total_requests = 0
    for _ in range(P6_PRESSURE_TARGET // 2):
        _seed_draft(client, auth_headers, pid)
        codes = _rush(client, auth_headers, pid, 2)
        total_requests += len(codes)
        if codes.count(200) >= 2:
            double_success_rounds += 1

    assert total_requests == P6_PRESSURE_TARGET, total_requests
    assert double_success_rounds == 0, f"压迫下出现 {double_success_rounds} 轮双成无锁事故"

    with db.connect() as conn:
        dup = conn.execute(
            """SELECT COUNT(*) c FROM (
                 SELECT unit_code, COUNT(*) n FROM settlement_entries
                 WHERE period_id=? AND entry_kind='formal'
                 GROUP BY unit_code HAVING n > 1)""",
            (pid,),
        ).fetchone()["c"]
        leftover = conn.execute(
            "SELECT COUNT(*) c FROM row_locks WHERE lock_key=?", (LOCK_KEY,)
        ).fetchone()["c"]
    assert dup == 0, "同一机组正式封存位不得因争用重复入账"
    assert leftover == 0
