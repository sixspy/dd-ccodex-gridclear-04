"""出清快照封存：封存后方许正式结算回写。

gridclear-04 甲路径：试算快照触封存/升正写口时整笔拒写并同事务回滚，
正式封存链零增。封存资格只认 formal 跑次 + formal_chain 账 + pending_seal 态，
试算簿（trial_book）永不进入封存候选。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from auth import AuthHeader, require_dispatcher
from db import connect, now_iso, write_audit, write_history

router = APIRouter(tags=["snapshots"])

SEALABLE_STATUS = "pending_seal"
FORMAL_LEDGER = "formal_chain"


def snapshot_is_sealable(snap) -> bool:
    """服务端唯一封存判据：正式跑次、正式封存账、待封存态，三者齐备。"""
    return bool(
        snap["run_mode"] == "formal"
        and snap["ledger_kind"] == FORMAL_LEDGER
        and snap["snapshot_status"] == SEALABLE_STATUS
    )


def _present(row) -> dict:
    item = dict(row)
    item["sealable"] = 1 if snapshot_is_sealable(row) else 0
    return item


@router.get("/api/snapshots")
def list_snapshots(authorization: AuthHeader):
    from auth import require_user

    require_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            """SELECT cs.*, dp.period_code, md.trade_date, cr.run_mode
               FROM clearing_snapshots cs
               JOIN delivery_periods dp ON dp.id=cs.period_id
               JOIN market_days md ON md.id=dp.market_day_id
               JOIN clearing_runs cr ON cr.id=cs.run_id
               ORDER BY cs.id DESC"""
        ).fetchall()
    return {"items": [_present(r) for r in rows]}


@router.post("/api/snapshots/{snapshot_id}/seal")
def seal_snapshot(snapshot_id: int, authorization: AuthHeader):
    user = require_dispatcher(authorization)
    with connect() as conn:
        snap = conn.execute(
            """SELECT cs.*, cr.run_mode
               FROM clearing_snapshots cs
               JOIN clearing_runs cr ON cr.id=cs.run_id
               WHERE cs.id=?""",
            (snapshot_id,),
        ).fetchone()
        if not snap:
            raise HTTPException(404, "出清快照不存在")
        if snap["run_mode"] == "trial" or snap["ledger_kind"] != FORMAL_LEDGER:
            raise HTTPException(409, "试算快照属试算簿，禁止封存进正式封存链")
        if snap["snapshot_status"] == "sealed":
            raise HTTPException(409, "快照已封存")
        if snap["snapshot_status"] != SEALABLE_STATUS:
            raise HTTPException(409, "快照状态不可封存")

        # 条件更新：并发双封存只有一路 rowcount=1，另一路同事务回滚。
        cur = conn.execute(
            """UPDATE clearing_snapshots SET snapshot_status='sealed', sealed_at=?, sealed_by=?
               WHERE id=? AND snapshot_status=? AND ledger_kind=?""",
            (now_iso(), user, snapshot_id, SEALABLE_STATUS, FORMAL_LEDGER),
        )
        if cur.rowcount != 1:
            conn.rollback()
            write_audit(
                conn, user, "封存锁争用痕", f"snapshot:{snapshot_id}", {}
            )
            conn.commit()
            raise HTTPException(409, "快照已被并发封存，本次拒写")
        write_history(
            conn,
            "clearing_snapshots",
            snapshot_id,
            "snapshot_status",
            snap["snapshot_status"],
            "sealed",
            user,
        )
        write_audit(conn, user, "封存出清快照", f"snapshot:{snapshot_id}", {})
        conn.commit()
    return {"id": snapshot_id, "snapshot_status": "sealed"}
