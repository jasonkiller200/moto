"""Record 模型單測：compute_due_items 到期邏輯 + 里程語意（latest_odometer / for_vehicle）。

涵蓋批次3健康檢查指出的兩塊邏輯：
- compute_due_items 純函數（ok / soon / overdue 邊界、跳過規則、排序）
- latest_odometer 回傳 MAX(odometer)（而非日期最新紀錄）、for_vehicle 排序

執行：於專案根目錄執行 .venv/Scripts/python.exe -m pytest
"""
from datetime import date

import pytest

from app.models.record import Record, RecordModel, compute_due_items


def make_record(rid, date_str, odometer, categories=(), **kw):
    """建立 Record 實例（純函數測試用，不需資料庫）。"""
    return Record(
        id=rid,
        vehicle_id=kw.get("vehicle_id", 1),
        date=date_str,
        odometer=odometer,
        oil_spec=kw.get("oil_spec", ""),
        cost=kw.get("cost", 0.0),
        categories=list(categories),
        photo_names=kw.get("photo_names", []),
        notes=kw.get("notes", ""),
    )


# =============================================================================
# compute_due_items：純函數（無資料庫）
# =============================================================================

def test_overdue_by_km():
    rules = {"oil": {"km": 1500, "days": 365}}
    records = [make_record(1, "2025-01-01", 500, ["oil"])]
    items = compute_due_items(records, rules, latest_odometer=2000, today=date(2025, 1, 20))
    assert len(items) == 1
    it = items[0]
    assert it["status"] == "overdue"
    assert it["category"] == "oil"
    assert it["km_since"] == 1500
    assert it["days_since"] == 19
    assert it["last_odometer"] == 500
    assert it["last_date"] == "2025-01-01"


def test_ok_when_below_all_thresholds():
    rules = {"oil": {"km": 1500, "days": 365}}
    records = [make_record(1, "2025-01-01", 500, ["oil"])]
    # km_since=1000 < 1200 (80%)；days_since=19 < 365
    items = compute_due_items(records, rules, latest_odometer=1500, today=date(2025, 1, 20))
    assert len(items) == 1
    assert items[0]["status"] == "ok"
    assert items[0]["km_since"] == 1000


def test_soon_at_80_percent_km():
    rules = {"oil": {"km": 1500, "days": 365}}
    records = [make_record(1, "2025-01-01", 500, ["oil"])]
    # km_since=1200 == 1500*0.8 → soon（尚未 overdue）
    items = compute_due_items(records, rules, latest_odometer=1700, today=date(2025, 1, 20))
    assert len(items) == 1
    assert items[0]["status"] == "soon"


def test_overdue_by_days_only_when_km_disabled():
    rules = {"gear": {"km": 0, "days": 365}}
    records = [make_record(1, "2024-01-01", 100, ["gear"])]
    # 2025-01-02 距 2024-01-01 共 367 天（2024 為閏年）>= 365 → overdue
    items = compute_due_items(records, rules, latest_odometer=150, today=date(2025, 1, 2))
    assert len(items) == 1
    assert items[0]["status"] == "overdue"
    assert items[0]["days_since"] == 367


def test_soon_by_days():
    rules = {"gear": {"km": 0, "days": 365}}
    records = [make_record(1, "2024-01-01", 100, ["gear"])]
    # 2024-12-01 距 2024-01-01 共 335 天（2024 為閏年）>= 292 (80%) → soon
    items = compute_due_items(records, rules, latest_odometer=120, today=date(2024, 12, 1))
    assert len(items) == 1
    assert items[0]["status"] == "soon"
    assert items[0]["days_since"] == 335


def test_category_without_records_is_skipped():
    rules = {"oil": {"km": 1000, "days": 365}, "tire": {"km": 1000, "days": 365}}
    records = [make_record(1, "2025-01-01", 500, ["oil"])]
    items = compute_due_items(records, rules, latest_odometer=2000, today=date(2025, 1, 20))
    assert [it["category"] for it in items] == ["oil"]


def test_disabled_rule_is_skipped():
    rules = {"other": {"km": 0, "days": 0}}
    records = [make_record(1, "2025-01-01", 500, ["other"])]
    items = compute_due_items(records, rules, latest_odometer=2000, today=date(2025, 1, 20))
    assert items == []


def test_malformed_rules_are_skipped_without_error():
    rules = {
        "bad_str": "not-a-dict",
        "bad_num": {"km": "abc", "days": 5},
        "good": {"km": 100, "days": 0},
    }
    records = [
        make_record(1, "2025-01-01", 500, ["bad_str", "bad_num", "good"]),
    ]
    items = compute_due_items(records, rules, latest_odometer=650, today=date(2025, 1, 20))
    assert [it["category"] for it in items] == ["good"]
    # km_since=150 >= 100 → overdue
    assert items[0]["status"] == "overdue"


def test_multi_category_record_counts_for_each_category():
    rules = {"oil": {"km": 1000, "days": 0}, "gear": {"km": 1000, "days": 0}}
    records = [make_record(1, "2025-01-01", 100, ["oil", "gear"])]
    items = compute_due_items(records, rules, latest_odometer=1200, today=date(2025, 1, 20))
    assert {it["category"] for it in items} == {"oil", "gear"}
    for it in items:
        assert it["status"] == "overdue"
        assert it["km_since"] == 1100


def test_last_record_is_max_by_odometer_then_date():
    rules = {"oil": {"km": 1000, "days": 0}}
    # odo 1000 的紀錄日期較舊，但 (odometer, date) tuple 較大 → 才是「最近一次」
    records = [
        make_record(1, "2025-01-10", 800, ["oil"]),
        make_record(2, "2025-01-05", 1000, ["oil"]),
    ]
    items = compute_due_items(records, rules, latest_odometer=2000, today=date(2025, 1, 20))
    assert items[0]["last_odometer"] == 1000
    assert items[0]["last_date"] == "2025-01-05"
    assert items[0]["km_since"] == 1000


def test_last_record_tie_breaks_by_date():
    rules = {"oil": {"km": 1000, "days": 0}}
    records = [
        make_record(1, "2025-01-05", 1000, ["oil"]),
        make_record(2, "2025-02-01", 1000, ["oil"]),
    ]
    items = compute_due_items(records, rules, latest_odometer=2000, today=date(2025, 2, 10))
    assert items[0]["last_date"] == "2025-02-01"


def test_km_since_clamped_at_zero_when_odometer_goes_backwards():
    rules = {"oil": {"km": 1000, "days": 365}}
    records = [make_record(1, "2025-01-01", 500, ["oil"])]
    items = compute_due_items(records, rules, latest_odometer=100, today=date(2025, 1, 2))
    assert len(items) == 1
    assert items[0]["km_since"] == 0
    assert items[0]["status"] == "ok"


def test_sort_order_overdue_soon_ok():
    rules = {
        "oil": {"km": 1000, "days": 0},   # km_since=1200 >= 1000 → overdue
        "gear": {"km": 1000, "days": 0},  # km_since=800 == 80% → soon
        "tire": {"km": 1000, "days": 0},  # km_since=200 → ok
    }
    records = [
        make_record(1, "2025-01-01", 0, ["oil"]),
        make_record(2, "2025-01-01", 400, ["gear"]),
        make_record(3, "2025-01-01", 800, ["tire"]),
    ]
    items = compute_due_items(records, rules, latest_odometer=1200, today=date(2025, 1, 2))
    assert [it["category"] for it in items] == ["oil", "gear", "tire"]
    assert [it["status"] for it in items] == ["overdue", "soon", "ok"]


def test_latest_odometer_zero_or_none_defaults_to_zero():
    rules = {"oil": {"km": 1000, "days": 0}}
    records = [make_record(1, "2025-01-01", 500, ["oil"])]
    # latest_odometer=None → 視為 0 → km_since=0 → ok
    items = compute_due_items(records, rules, latest_odometer=None, today=date(2025, 1, 2))
    assert items[0]["km_since"] == 0
    assert items[0]["status"] == "ok"


# =============================================================================
# 里程語意：latest_odometer / for_vehicle（需資料庫，使用暫存 DB）
# =============================================================================

@pytest.fixture
def temp_db(tmp_path):
    """將 app.models.database.DB_PATH 指向暫存檔案並建表（測試後还原）。"""
    import app.models.database as database

    original = database.DB_PATH
    database.DB_PATH = str(tmp_path / "test.db")
    with database.db() as conn:
        conn.executescript(database.SCHEMA)
    yield database
    database.DB_PATH = original


def _seed_vehicle_and_records(dbmod, rows):
    """建立測試車輛 + 紀錄，回傳 vehicle id。"""
    with dbmod.db() as conn:
        cur = conn.execute(
            "INSERT INTO vehicles (name, type, has_gear_oil, category_list, default_spec, maintenance_rules, current_odometer) "
            "VALUES (?,?,?,?,?,?,?)",
            ("test-bike", "bike", 0, "[]", "5W-30", "{}", 0),
        )
        vid = cur.lastrowid
        for date_str, odometer in rows:
            conn.execute(
                "INSERT INTO records (vehicle_id, date, odometer, category, oil_spec, cost, photo_name, notes) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (vid, date_str, odometer, "[]", "", 0, "", ""),
            )
    return vid


def test_latest_odometer_is_max_not_latest_by_date(temp_db):
    vid = _seed_vehicle_and_records(temp_db, [
        ("2024-01-01", 100),
        ("2025-01-01", 150),   # 日期最新，但里程非最大
        ("2024-02-01", 200),   # 里程最大
    ])
    assert RecordModel.latest_odometer(vid) == 200


def test_latest_odometer_none_for_vehicle_without_records(temp_db):
    with temp_db.db() as conn:
        cur = conn.execute(
            "INSERT INTO vehicles (name, type, has_gear_oil, category_list, default_spec, maintenance_rules, current_odometer) "
            "VALUES (?,?,?,?,?,?,?)",
            ("empty-bike", "bike", 0, "[]", "5W-30", "{}", 0),
        )
        vid = cur.lastrowid
    assert RecordModel.latest_odometer(vid) is None


def test_for_vehicle_orders_by_odometer_desc_then_date_desc(temp_db):
    vid = _seed_vehicle_and_records(temp_db, [
        ("2024-01-01", 100),
        ("2025-01-01", 150),
        ("2024-02-01", 200),
        ("2024-02-02", 200),   # 同里程 → 日期較新者在前
    ])
    records = RecordModel.for_vehicle(vid)
    assert [r.odometer for r in records] == [200, 200, 150, 100]
    assert [r.date for r in records[:2]] == ["2024-02-02", "2024-02-01"]


def test_for_vehicle_empty_for_vehicle_without_records(temp_db):
    with temp_db.db() as conn:
        cur = conn.execute(
            "INSERT INTO vehicles (name, type, has_gear_oil, category_list, default_spec, maintenance_rules, current_odometer) "
            "VALUES (?,?,?,?,?,?,?)",
            ("empty-bike2", "bike", 0, "[]", "5W-30", "{}", 0),
        )
        vid = cur.lastrowid
    assert RecordModel.for_vehicle(vid) == []


def test_record_roundtrip_multi_category_and_photos(temp_db):
    """create/get 往返：多項目與多照片清單正確存取。"""
    with temp_db.db() as conn:
        cur = conn.execute(
            "INSERT INTO vehicles (name, type, has_gear_oil, category_list, default_spec, maintenance_rules, current_odometer) "
            "VALUES (?,?,?,?,?,?,?)",
            ("roundtrip-bike", "bike", 0, "[]", "5W-30", "{}", 0),
        )
        vid = cur.lastrowid
    rid = RecordModel.create({
        "vehicle_id": vid,
        "date": "2025-03-01",
        "odometer": 750,
        "categories": ["oil", "tire"],
        "photo_names": ["a.jpg", "b.jpg"],
        "oil_spec": "5W-30",
        "cost": 320.5,
        "notes": "test",
    })
    rec = RecordModel.get(rid)
    assert rec.categories == ["oil", "tire"]
    assert rec.photo_names == ["a.jpg", "b.jpg"]
    assert rec.cost == 320.5
    assert rec.category == "oil"          # 向下相容 property
    assert rec.photo_name == "a.jpg"
    assert rec.date_obj == date(2025, 3, 1)
    RecordModel.delete(rid)
    assert RecordModel.get(rid) is None


def test_save_record_syncs_vehicle_current_odometer_if_higher(temp_db):
    """新增或編輯保養紀錄時，若紀錄里程高於車輛目前里程應自動同步；較低則不倒退。"""
    from app.controllers import RecordController
    from app.models import VehicleModel

    with temp_db.db() as conn:
        cur = conn.execute(
            "INSERT INTO vehicles (name, type, has_gear_oil, category_list, default_spec, maintenance_rules, current_odometer) "
            "VALUES (?,?,?,?,?,?,?)",
            ("g7-test", "機車", 0, "[]", "5W-30", "{}", 971),
        )
        vid = cur.lastrowid

    # 新增較高里程保養紀錄 → 自動同步目前里程
    rec = RecordController.save(
        vehicle_id=vid,
        data={"date": "2026-12-01", "odometer": 1009, "categories": ["機油"], "cost": 400},
    )
    assert VehicleModel.get(vid).current_odometer == 1009

    # 補登較低里程舊紀錄 → 不會倒退目前里程
    RecordController.save(
        vehicle_id=vid,
        data={"date": "2026-10-01", "odometer": 500, "categories": ["機油"], "cost": 350},
    )
    assert VehicleModel.get(vid).current_odometer == 1009

    # 編輯既有紀錄調高里程 → 同步更新目前里程
    RecordController.save(
        vehicle_id=vid,
        data={"date": "2026-12-01", "odometer": 1050, "categories": ["機油"], "cost": 400},
        edit_id=rec.id,
    )
    assert VehicleModel.get(vid).current_odometer == 1050
