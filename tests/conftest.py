"""gridclear-04 公共夹具：试算快照 / 封存链分账与事故复现。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import db
from app import app


@pytest.fixture(autouse=True)
def _gc04_db(tmp_path, monkeypatch):
    """每个用例独立 SQLite，避免试算锁痕与封存链互相污染。"""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "gc04.db")
    db.init_db()
    yield


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    token = client.post(
        "/api/login", json={"username": "dispatcher", "password": "grid123"}
    ).json()["token"]
    return {"Authorization": "Bearer " + token}


@pytest.fixture
def 试算快照被升正进正式封存链(client: TestClient, auth_headers: dict[str, str]) -> dict:
    """夹具：复现『试算跑次被当成可封存快照升正』的事故态。

    走真实试算出清接口落一条 trial 跑次，再把其快照伪装成 pending_seal
    ——等价于历史缺口里试算快照被塞进正式封存候选队列。
    """
    periods = client.get("/api/market/periods", headers=auth_headers).json()["items"]
    period_id = periods[0]["id"]
    trial = client.post(
        "/api/clearings/run",
        headers=auth_headers,
        json={"period_id": period_id, "run_mode": "trial"},
    ).json()
    with db.connect() as conn:
        conn.execute(
            "UPDATE clearing_snapshots SET snapshot_status='pending_seal' WHERE id=?",
            (trial["snapshot_id"],),
        )
        conn.commit()
    return {
        "period_id": period_id,
        "run_id": trial["run_id"],
        "snapshot_id": trial["snapshot_id"],
    }
