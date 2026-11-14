"""PWA 路由與離線佇列去重（client_uuid / 庫存 delta）單元測試。

執行：.venv/Scripts/python.exe -m pytest
"""
import io
import json

import pytest

import config
from app import create_app
from app.models import init_db, VehicleModel, RecordModel, PartModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_pwa.db"
    media_dir = tmp_path / "media"
    monkeypatch.setattr(config, "DB_PATH", str(db_file))
    monkeypatch.setattr(config, "MEDIA_DIR", str(media_dir))

    import app.models.database as db_mod
    import app.controllers.record_controller as rec_ctrl
    import app.views.page_routes as page_routes

    monkeypatch.setattr(db_mod, "DB_PATH", str(db_file))
    monkeypatch.setattr(db_mod, "MEDIA_DIR", str(media_dir))
    monkeypatch.setattr(rec_ctrl, "MEDIA_DIR", str(media_dir))
    monkeypatch.setattr(page_routes, "MEDIA_DIR", str(media_dir))

    init_db()
    flask_app = create_app()
    flask_app.config["TESTING"] = True
    return flask_app.test_client()


def test_pwa_routes(client):
    # /manifest.webmanifest
    res = client.get("/manifest.webmanifest")
    assert res.status_code == 200
    assert "application/manifest+json" in res.content_type
    data = json.loads(res.data.decode("utf-8"))
    assert data["display"] == "standalone"
    assert any(ic["sizes"] == "512x512" for ic in data["icons"])

    # /sw.js
    sw = client.get("/sw.js")
    assert sw.status_code == 200
    body = sw.data.decode("utf-8")
    assert "__CACHE_VERSION__" not in body
    assert "__PRECACHE_URLS__" not in body
    assert "/static/js/main.js" in body
    assert "/static/js/offlineStore.js" in body

    # /api/health
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.get_json()["ok"] is True


def test_record_client_uuid_idempotency(client):
    vid = VehicleModel.all()[0].id
    uuid_token = "rec-offline-uuid-001"

    def _post():
        return client.post(
            f"/api/vehicles/{vid}/records",
            data={
                "client_uuid": uuid_token,
                "date": "2026-11-14",
                "odometer": "1200",
                "categories": json.dumps(["機油"]),
                "oil_spec": "5W-30",
                "cost": "450",
                "notes": "離線新增測試",
                "photos": (io.BytesIO(b"\xff\xd8\xff\xe0fakejpeg"), "receipt.jpg"),
            },
            content_type="multipart/form-data",
        )

    r1 = _post()
    assert r1.status_code == 201
    id1 = r1.get_json()["record"]["id"]

    # 模擬斷線重傳同一筆 client_uuid：不應產生第二筆紀錄
    r2 = _post()
    assert r2.status_code == 201
    id2 = r2.get_json()["record"]["id"]
    assert id1 == id2
    assert len(RecordModel.for_vehicle(vid)) == 1


def test_part_client_uuid_and_stock_delta_idempotency(client):
    vid = VehicleModel.all()[0].id
    part_uuid = "part-offline-uuid-001"

    def _post_part():
        return client.post(
            f"/api/vehicles/{vid}/parts",
            data={
                "client_uuid": part_uuid,
                "name": "機油濾芯",
                "part_number": "15412-MGS-D21",
                "category": "機油",
                "stock_qty": "3",
                "reorder_point": "1",
            },
            content_type="multipart/form-data",
        )

    p1 = _post_part()
    assert p1.status_code == 201
    pid = p1.get_json()["part"]["id"]

    # 重送相同 client_uuid 不重複建立零件
    p2 = _post_part()
    assert p2.status_code == 201
    assert p2.get_json()["part"]["id"] == pid
    assert len(PartModel.for_vehicle(vid)) == 1

    # 庫存增減 delta（含 client_uuid 去重）
    s1 = client.put(f"/api/parts/{pid}/stock", json={"delta": -1, "client_uuid": "stock-op-1"})
    assert s1.status_code == 200
    assert s1.get_json()["part"]["stock_qty"] == 2

    # 同一組 stock-op-1 重送不會再扣一次
    s1_retry = client.put(f"/api/parts/{pid}/stock", json={"delta": -1, "client_uuid": "stock-op-1"})
    assert s1_retry.status_code == 200
    assert s1_retry.get_json()["part"]["stock_qty"] == 2

    # 新的操作編號才會繼續扣
    s2 = client.put(f"/api/parts/{pid}/stock", json={"delta": -1, "client_uuid": "stock-op-2"})
    assert s2.status_code == 200
    assert s2.get_json()["part"]["stock_qty"] == 1
