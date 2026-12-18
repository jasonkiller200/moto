"""API 契約、備份脫敏、檔案清理與資安防護整合測試。

執行：.venv/Scripts/python.exe -m pytest -v
"""
import io
import json
import os
import sqlite3
import zipfile
from datetime import date

import pytest

import config
from app import create_app
from app.controllers.backup_controller import BackupController
from app.models import PartModel, RecordModel, VehicleModel, init_db, inspection_status, set_setting


@pytest.fixture
def api_env(tmp_path, monkeypatch):
    db_file = tmp_path / "test_api.db"
    media_dir = tmp_path / "media"
    backup_dir = tmp_path / "backups"

    monkeypatch.setattr(config, "DB_PATH", str(db_file))
    monkeypatch.setattr(config, "MEDIA_DIR", str(media_dir))
    monkeypatch.setattr(config, "BASE_DIR", str(tmp_path))

    import app.controllers.backup_controller as bak_ctrl
    import app.controllers.record_controller as rec_ctrl
    import app.models.database as db_mod
    import app.views.page_routes as page_routes

    monkeypatch.setattr(db_mod, "DB_PATH", str(db_file))
    monkeypatch.setattr(db_mod, "MEDIA_DIR", str(media_dir))
    monkeypatch.setattr(rec_ctrl, "MEDIA_DIR", str(media_dir))
    monkeypatch.setattr(page_routes, "MEDIA_DIR", str(media_dir))
    monkeypatch.setattr(bak_ctrl, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(bak_ctrl, "DB_PATH", str(db_file))
    monkeypatch.setattr(bak_ctrl, "MEDIA_DIR", str(media_dir))
    monkeypatch.setattr(bak_ctrl, "BACKUP_DIR", str(backup_dir))

    init_db()
    flask_app = create_app()
    flask_app.config["TESTING"] = True
    return flask_app.test_client(), tmp_path, media_dir, backup_dir


def test_backup_scrubs_api_key_and_blocks_traversal(api_env):
    client, tmp_path, _media_dir, backup_dir = api_env
    set_setting("gemini_api_key", "AIzaSySecretKeyShouldNotLeak123456")

    res = client.post("/api/backup")
    assert res.status_code == 200
    fname = res.get_json()["backup"]["filename"]
    zip_path = backup_dir / fname
    assert zip_path.is_file()

    # 解壓備份中的 SQLite 確認明文 gemini_api_key 已被剔除
    extracted = tmp_path / "restored.db"
    with zipfile.ZipFile(zip_path, "r") as zf:
        assert zf.testzip() is None
        extracted.write_bytes(zf.read("garage_maintenance.db"))

    conn = sqlite3.connect(str(extracted))
    row = conn.execute("SELECT value FROM settings WHERE key='gemini_api_key'").fetchone()
    conn.close()
    assert row is None

    # 路徑穿越下載應被拒絕
    assert BackupController.download_path("../garage_maintenance.db") is None
    assert BackupController.download_path("not_a_backup.zip") is None
    bad_dl = client.get("/api/backup/..%2Ftest_api.db")
    assert bad_dl.status_code == 404


def test_record_edit_photo_cleanup_and_odometer_reconcile(api_env):
    client, _tmp_path, media_dir, _backup_dir = api_env
    vid = VehicleModel.all()[0].id

    # 建立含兩張照片的紀錄
    r1 = client.post(
        f"/api/vehicles/{vid}/records",
        data={
            "date": "2026-12-01",
            "odometer": "5000",
            "categories": json.dumps(["機油"]),
            "cost": "400",
            "photos": [
                (io.BytesIO(b"img1"), "p1.jpg"),
                (io.BytesIO(b"img2"), "p2.jpg"),
            ],
        },
        content_type="multipart/form-data",
    )
    assert r1.status_code == 201
    rec = r1.get_json()["record"]
    assert len(rec["photo_names"]) == 2
    assert VehicleModel.get(vid).current_odometer == 5000

    kept, removed = rec["photo_names"]
    # 編輯：調低里程且只保留第一張照片 → 舊照片應從磁碟移除、目前里程應回調
    r2 = client.put(
        f"/api/records/{rec['id']}",
        data={
            "date": "2026-12-01",
            "odometer": "4200",
            "categories": json.dumps(["機油"]),
            "cost": "400",
            "keep_photos": json.dumps([kept]),
        },
        content_type="multipart/form-data",
    )
    assert r2.status_code == 200
    assert os.path.isfile(media_dir / kept)
    assert not os.path.exists(media_dir / removed)
    assert VehicleModel.get(vid).current_odometer == 4200

    # 刪除紀錄 → 剩餘照片移除、目前里程歸零
    r3 = client.delete(f"/api/records/{rec['id']}")
    assert r3.status_code == 200
    assert not os.path.exists(media_dir / kept)
    assert VehicleModel.get(vid).current_odometer == 0


def test_invalid_upload_extension_leaves_no_orphan_files(api_env):
    client, _tmp_path, media_dir, _backup_dir = api_env
    vid = VehicleModel.all()[0].id
    before = set(os.listdir(media_dir)) if media_dir.exists() else set()

    # 第一張合法、第二張非法 .html → 應整批拒絕且不殘留第一張
    res = client.post(
        f"/api/vehicles/{vid}/records",
        data={
            "date": "2026-12-02",
            "odometer": "1200",
            "categories": json.dumps(["機油"]),
            "cost": "300",
            "photos": [
                (io.BytesIO(b"ok"), "good.jpg"),
                (io.BytesIO(b"<script>alert(1)</script>"), "evil.html"),
            ],
        },
        content_type="multipart/form-data",
    )
    assert res.status_code == 400
    after = set(os.listdir(media_dir)) if media_dir.exists() else set()
    assert after == before


def test_vehicle_api_validation_and_csv_formula_sanitization(api_env):
    client, _tmp_path, _media_dir, _backup_dir = api_env

    # 非 dict JSON → 400（不可 500）
    r_bad = client.post("/api/vehicles", json=["not", "a", "dict"])
    assert r_bad.status_code == 400

    # 不支援的車種 → 400
    r_type = client.post("/api/vehicles", json={"name": "飛機", "type": "飛機"})
    assert r_type.status_code == 400

    # 更新不存在車輛 → 404
    r_404 = client.put("/api/vehicles/999999", json={"name": "Ghost"})
    assert r_404.status_code == 404

    # CSV 匯出防公式注入
    vid = VehicleModel.all()[0].id
    r_rec = client.post(
        f"/api/vehicles/{vid}/records",
        data={
            "date": "2026-12-03",
            "odometer": "1000",
            "categories": json.dumps(["機油"]),
            "oil_spec": "=SUM(A1:A2)",
            "cost": "350",
            "notes": "+cmd|' /C calc'!A0",
        },
        content_type="multipart/form-data",
    )
    assert r_rec.status_code == 201
    csv_res = client.get(f"/api/vehicles/{vid}/records.csv")
    assert csv_res.status_code == 200
    text = csv_res.data.decode("utf-8-sig")
    assert "'=SUM(A1:A2)" in text
    assert "'+cmd" in text

    # HTTP 基礎安全標頭
    assert csv_res.headers.get("X-Content-Type-Options") == "nosniff"
    assert csv_res.headers.get("X-Frame-Options") == "SAMEORIGIN"


def test_inspection_exempt_period_last_inspect_respects_first_due():
    # 未滿 5 年免檢期內若曾做過過戶／臨時檢驗，不應提前於滿 5 年首檢日要求定檢
    r = inspection_status("2023-01-01", "2024-06-01", "汽車", today=date(2025, 1, 1))
    assert r["due_date"] == "2028-01-01"
    assert r["status"] == "ok"
