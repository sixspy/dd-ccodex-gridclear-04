"""gridclear-04 失败测甲：试算快照不得写入正式 sealed 封存栏。"""
from __future__ import annotations

import json

import db


def _sealed_trial_rows() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT cs.id, cs.snapshot_status, cr.run_mode
               FROM clearing_snapshots cs
               JOIN clearing_runs cr ON cr.id=cs.run_id
               WHERE cs.snapshot_status='sealed' AND cr.run_mode='trial'"""
        ).fetchall()
    return [dict(r) for r in rows]


def test_incident_fixture_trial_snapshot_rejected_at_seal(
    client, auth_headers, 试算快照被升正进正式封存链
):
    """夹具事故态：试算快照已混入 pending_seal 队列，封存口须整笔拒写。"""
    snap_id = 试算快照被升正进正式封存链["snapshot_id"]
    resp = client.post(f"/api/snapshots/{snap_id}/seal", headers=auth_headers)
    assert resp.status_code == 409, resp.text
    assert "试算" in resp.json()["detail"]
    assert _sealed_trial_rows() == [], "试算快照不得进入正式封存链"


def test_trial_run_stays_out_of_formal_chain(client, auth_headers):
    periods = client.get("/api/market/periods", headers=auth_headers).json()["items"]
    pid = periods[0]["id"]
    trial = client.post(
        "/api/clearings/run",
        headers=auth_headers,
        json={"period_id": pid, "run_mode": "trial"},
    ).json()
    assert trial["persisted_formal_snapshot"] is False

    with db.connect() as conn:
        row = conn.execute(
            """SELECT cs.snapshot_status, cr.run_mode
               FROM clearing_snapshots cs JOIN clearing_runs cr ON cr.id=cs.run_id
               WHERE cs.id=?""",
            (trial["snapshot_id"],),
        ).fetchone()
        pending_formal = conn.execute(
            """SELECT COUNT(*) c FROM clearing_snapshots cs
               JOIN clearing_runs cr ON cr.id=cs.run_id
               WHERE cr.run_mode='trial' AND cs.snapshot_status!='trial'"""
        ).fetchone()["c"]
    assert row["snapshot_status"] == "trial"
    assert row["run_mode"] == "trial"
    assert pending_formal == 0, "试算跑次不得产生可封存态快照"


def test_legacy_sealed_trial_snapshot_cannot_back_settlement(client, auth_headers):
    """历史脏数据：即使 trial 快照被写成 sealed，也不得充当升正依据。"""
    periods = client.get("/api/market/periods", headers=auth_headers).json()["items"]
    pid = periods[0]["id"]
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO clearing_runs(period_id,run_mode,marginal_price,total_cleared_mwh,
               runner,created_at,payload_json) VALUES (?,?,?,?,?,?,?)""",
            (pid, "trial", 99.0, 12.0, "dispatcher", db.now_iso(), "{}"),
        )
        run_id = cur.lastrowid
        detail = {
            "slices": [{"unit_code": "U-TH-01", "cleared_mwh": 12.0, "offer_price": 99.0}]
        }
        cur = conn.execute(
            """INSERT INTO clearing_snapshots(run_id,period_id,snapshot_status,marginal_price,
               total_cleared_mwh,detail_json,created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (run_id, pid, "sealed", 99.0, 12.0, json.dumps(detail), db.now_iso()),
        )
        snap_id = cur.lastrowid
        conn.execute(
            """INSERT INTO settlement_entries(period_id,unit_code,energy_mwh,price_yuan_mwh,
               amount_yuan,entry_kind,snapshot_id,created_at,created_by)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (pid, "U-TH-01", 12.0, 99.0, 1188.0, "draft", None, db.now_iso(), "dispatcher"),
        )
        conn.commit()

    post = client.post(
        "/api/settlements/post_formal", headers=auth_headers, json={"period_id": pid}
    )
    assert post.status_code == 409, post.text

    promo = client.post(
        "/api/settlements/promote", headers=auth_headers, json={"period_id": pid}
    )
    assert promo.status_code == 409, promo.text

    with db.connect() as conn:
        formal = conn.execute(
            "SELECT COUNT(*) c FROM settlement_entries WHERE period_id=? AND entry_kind='formal'",
            (pid,),
        ).fetchone()["c"]
        sealed_refs = conn.execute(
            "SELECT COUNT(*) c FROM settlement_entries WHERE snapshot_id=?", (snap_id,)
        ).fetchone()["c"]
    assert formal == 0
    assert sealed_refs == 0
