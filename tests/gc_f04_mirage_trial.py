"""gridclear-04 失败测乙：出清看板不得把试算映成可封存假绿。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_board_keeps_trial_off_formal_chain(client, auth_headers):
    periods = client.get("/api/market/periods", headers=auth_headers).json()["items"]
    pid = periods[0]["id"]
    trial = client.post(
        "/api/clearings/run",
        headers=auth_headers,
        json={"period_id": pid, "run_mode": "trial"},
    ).json()

    board = client.get(f"/api/market/dashboard/{pid}", headers=auth_headers).json()
    assert board["latest_snapshot"] is None, "试算快照不得占据正式封存链位"
    assert board["trial_snapshot"] is not None
    assert board["trial_snapshot"]["id"] == trial["snapshot_id"]
    assert board["trial_snapshot"]["snapshot_status"] == "trial"
    assert board["trial_snapshot"]["ledger_kind"] == "trial_book"
    assert board["trial_snapshot"]["sealable"] in (0, False)
    assert board["formal_settlement_mwh"] == 0

    items = client.get("/api/snapshots", headers=auth_headers).json()["items"]
    row = next(x for x in items if x["id"] == trial["snapshot_id"])
    assert row["ledger_kind"] == "trial_book"
    assert row["sealable"] in (0, False)


def test_late_trial_cannot_mask_formal_board(client, auth_headers):
    periods = client.get("/api/market/periods", headers=auth_headers).json()["items"]
    pid = periods[0]["id"]
    client.post(f"/api/gates/{pid}/close", headers=auth_headers)
    formal = client.post(
        "/api/clearings/run",
        headers=auth_headers,
        json={"period_id": pid, "run_mode": "formal"},
    ).json()
    trial = client.post(
        "/api/clearings/run",
        headers=auth_headers,
        json={"period_id": pid, "run_mode": "trial"},
    ).json()

    board = client.get(f"/api/market/dashboard/{pid}", headers=auth_headers).json()
    assert board["latest_snapshot"]["id"] == formal["snapshot_id"]
    assert board["latest_snapshot"]["snapshot_status"] == "pending_seal"
    assert board["latest_snapshot"]["ledger_kind"] == "formal_chain"
    assert board["latest_snapshot"]["sealable"] in (1, True)
    assert board["trial_snapshot"]["id"] == trial["snapshot_id"]
    assert board["trial_snapshot"]["sealable"] in (0, False)


def test_board_page_uses_mutual_exclusion_checkboxes_not_slider():
    board = (ROOT / "frontend/js/views/clearing_board.js").read_text(encoding="utf-8")
    app_js = (ROOT / "frontend/js/app.js").read_text(encoding="utf-8")

    assert 'type="range"' not in board, "禁止滑杆改态"
    assert board.count('type="checkbox"') >= 2, "试算与封存链须以互斥勾选呈现"
    assert "试算" in board and "封存链" in board
    assert "runMode" in board and "runMode" in app_js
    assert "setRunMode" in app_js
    # 封存候选只能取正式封存链的可封存快照，试算簿不得入选
    assert "sealable" in app_js
    assert "试算簿" in app_js
