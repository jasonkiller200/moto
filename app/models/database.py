"""資料庫連線管理、資料表建立與舊版 schema 遷移。

連線策略：每次操作開一個「短命連線」（context manager），
成功自動 commit、例外自動 rollback、結束必關閉。
這從根上避免舊版「共享連線 + 未 commit 交易」造成 database is locked。
"""
import json
import os
import sqlite3
from contextlib import contextmanager

from config import (
    DB_PATH,
    MEDIA_DIR,
    DEFAULT_VEHICLES,
    CATEGORY_PRESETS,
    DEFAULT_SPEC,
    default_maintenance_rules,
    preset_key,
)


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    # 先設 busy_timeout，再切 WAL（切 journal_mode 瞬間需獨佔，可等待其他連線釋放）
    conn.execute("PRAGMA busy_timeout=5000")
    # WAL 讓「讀」與「寫」可並行（Flask threaded + AI 背景執行緒併發時避免 database is locked）
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def parse_photo_list(raw) -> list[str]:
    """將資料庫中的 photo_name 欄位（可能為空、單一檔名字串或 JSON 陣列字串）解析為 list[str]。"""
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    text = str(raw).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except json.JSONDecodeError:
            pass
    return [text]


def dump_photo_list(photos: list[str]) -> str:
    """將照片檔名清單序列化為 JSON 字串儲存（空清單存空字串）。"""
    cleaned = [str(x).strip() for x in (photos or []) if str(x).strip()]
    if not cleaned:
        return ""
    return json.dumps(cleaned, ensure_ascii=False)


def parse_item_list(raw) -> list[str]:
    """解析字串清單欄位（如保養項目）：空值 / 單一字串 / JSON 陣列字串 → list[str]（與 parse_photo_list 同規則）。"""
    return parse_photo_list(raw)


def dump_item_list(items) -> str:
    """將字串清單（如保養項目）序列化為 JSON 字串儲存（空清單存空字串）。"""
    return dump_photo_list(items)


SCHEMA = """
CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    type TEXT NOT NULL,
    has_gear_oil INTEGER NOT NULL DEFAULT 0,
    category_list TEXT,
    default_spec TEXT,
    license_plate TEXT NOT NULL DEFAULT '',
    engine_number TEXT NOT NULL DEFAULT '',
    manufacture_date TEXT NOT NULL DEFAULT '',
    issue_date TEXT NOT NULL DEFAULT '',
    first_reg_date TEXT NOT NULL DEFAULT '',
    last_inspect_date TEXT NOT NULL DEFAULT '',
    maintenance_rules TEXT NOT NULL DEFAULT '{}',
    current_odometer INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    odometer INTEGER NOT NULL,
    category TEXT,
    oil_spec TEXT,
    cost REAL,
    photo_name TEXT,
    notes TEXT,
    client_uuid TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id)
);

CREATE INDEX IF NOT EXISTS idx_records_vehicle ON records (vehicle_id, odometer);

CREATE TABLE IF NOT EXISTS parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    part_number TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    spec TEXT NOT NULL DEFAULT '',
    reference_price REAL NOT NULL DEFAULT 0,
    photo_name TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    stock_qty INTEGER NOT NULL DEFAULT 0,
    reorder_point INTEGER NOT NULL DEFAULT 0,
    client_uuid TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id)
);

CREATE INDEX IF NOT EXISTS idx_parts_vehicle ON parts (vehicle_id, category);

-- PWA 離線同步去重表：記錄已執行的庫存增減等冪等操作編號
CREATE TABLE IF NOT EXISTS sync_mutations (
    client_uuid TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ai_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '新對話',
    sdk_conversation_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id)
);

CREATE INDEX IF NOT EXISTS idx_ai_sessions_vehicle ON ai_sessions (vehicle_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS ai_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    tool_calls TEXT NOT NULL DEFAULT '[]',
    attachments TEXT NOT NULL DEFAULT '[]',
    engine_label TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES ai_sessions(id)
);

CREATE INDEX IF NOT EXISTS idx_ai_messages_session ON ai_messages (session_id, id ASC);

-- AI 背景任務狀態持久化：服務重啟後，殘留 pending 的 job 可標記為 lost（前端顯示「AI 回覆遺失」而非無所適從）
CREATE TABLE IF NOT EXISTS ai_jobs (
    job_id TEXT PRIMARY KEY,
    session_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_ai_jobs_session ON ai_jobs (session_id, created_at DESC);
"""

VEHICLES_TABLE = """
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    type TEXT NOT NULL,
    has_gear_oil INTEGER NOT NULL DEFAULT 0,
    category_list TEXT,
    default_spec TEXT,
    license_plate TEXT NOT NULL DEFAULT '',
    engine_number TEXT NOT NULL DEFAULT '',
    manufacture_date TEXT NOT NULL DEFAULT '',
    issue_date TEXT NOT NULL DEFAULT ''
"""

RECORDS_TABLE = """
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    odometer INTEGER NOT NULL,
    category TEXT,
    oil_spec TEXT,
    cost REAL,
    photo_name TEXT,
    notes TEXT,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id)
"""


def init_db() -> None:
    """建表 + 遷移 + 首次啟動 seed（冪等，可每次執行都呼叫）。"""
    os.makedirs(MEDIA_DIR, exist_ok=True)
    with db() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
        _seed_default_vehicles(conn)


def _migrate(conn) -> None:
    """升級舊版資料庫：
    1. vehicles 補 has_gear_oil / category_list / default_spec 以及
       license_plate / engine_number / manufacture_date / issue_date 欄位。
    2. records.cost 由 INTEGER 重建為 REAL。
    3. records.photo_name 由單一檔名無痛轉為 JSON 陣列格式（支援單次保養多張照片）。
    """
    vcols = {r[1] for r in conn.execute("PRAGMA table_info(vehicles)")}
    if "has_gear_oil" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN has_gear_oil INTEGER NOT NULL DEFAULT 0")
    if "category_list" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN category_list TEXT")
    if "default_spec" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN default_spec TEXT")
    if "license_plate" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN license_plate TEXT NOT NULL DEFAULT ''")
    if "engine_number" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN engine_number TEXT NOT NULL DEFAULT ''")
    if "manufacture_date" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN manufacture_date TEXT NOT NULL DEFAULT ''")
    if "issue_date" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN issue_date TEXT NOT NULL DEFAULT ''")
    # 定期檢驗（車檢）：初登記日（到期計算基準）與最近車檢完成日
    if "first_reg_date" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN first_reg_date TEXT NOT NULL DEFAULT ''")
    if "last_inspect_date" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN last_inspect_date TEXT NOT NULL DEFAULT ''")
    # 排氣量（cc）：機車 250cc 上下車檢分流（0 = 未填）
    if "cc" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN cc INTEGER NOT NULL DEFAULT 0")

    for row in conn.execute("SELECT id, name, type, has_gear_oil, category_list FROM vehicles"):
        if row["category_list"]:
            continue
        if row["type"] == "汽車":
            key = "car"
            gear = False
        elif row["name"] == "光陽 G7":
            key = "scooter_cvt"
            gear = False
        else:
            key = "scooter_gear"
            gear = True
        conn.execute(
            "UPDATE vehicles SET has_gear_oil=?, category_list=?, default_spec=? WHERE id=?",
            (int(gear), json.dumps(CATEGORY_PRESETS[key], ensure_ascii=False), DEFAULT_SPEC[key], row["id"]),
        )

    rcost = [r for r in conn.execute("PRAGMA table_info(records)") if r[1] == "cost"]
    if rcost and rcost[0][2].upper() == "INTEGER":
        conn.execute("ALTER TABLE records RENAME TO records_legacy")
        conn.execute(f"CREATE TABLE records ({RECORDS_TABLE})")
        conn.execute(
            """
            INSERT INTO records (id, vehicle_id, date, odometer, category, oil_spec, cost, photo_name, notes)
            SELECT id, vehicle_id, date, odometer, category, oil_spec, cost, photo_name, notes
            FROM records_legacy
            """
        )
        conn.execute("DROP TABLE records_legacy")

    # 將舊版單一字串格式的 photo_name 轉為 JSON 陣列字串
    for row in conn.execute("SELECT id, photo_name FROM records WHERE photo_name IS NOT NULL AND photo_name != ''"):
        raw = str(row["photo_name"]).strip()
        if not raw.startswith("["):
            conn.execute(
                "UPDATE records SET photo_name=? WHERE id=?",
                (dump_photo_list([raw]), row["id"]),
            )

    # Batch 3：將舊版 records.category 單一字串轉為 JSON 陣列字串（單次保養可涵蓋多項目）
    for row in conn.execute("SELECT id, category FROM records WHERE category IS NOT NULL AND category != ''"):
        raw = str(row["category"]).strip()
        if raw and not raw.startswith("["):
            conn.execute(
                "UPDATE records SET category=? WHERE id=?",
                (dump_item_list([raw]), row["id"]),
            )

    # 升級 ai_messages 補上 attachments 欄位（儲存上傳圖片與文件清單）
    mcols = {r[1] for r in conn.execute("PRAGMA table_info(ai_messages)")}
    if mcols and "attachments" not in mcols:
        conn.execute("ALTER TABLE ai_messages ADD COLUMN attachments TEXT NOT NULL DEFAULT '[]'")

    # Batch 2：vehicles 補 maintenance_rules 欄位（保養到期提醒間距，JSON：{項目: {"km": int, "days": int}}）
    if "maintenance_rules" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN maintenance_rules TEXT NOT NULL DEFAULT '{}'")

    # Batch 2：parts 補庫存欄位（目前庫存 / 補貨門檻）
    pcols = {r[1] for r in conn.execute("PRAGMA table_info(parts)")}
    if "stock_qty" not in pcols:
        conn.execute("ALTER TABLE parts ADD COLUMN stock_qty INTEGER NOT NULL DEFAULT 0")
    if "reorder_point" not in pcols:
        conn.execute("ALTER TABLE parts ADD COLUMN reorder_point INTEGER NOT NULL DEFAULT 0")

    # Batch 4：vehicles 補 current_odometer 欄位（目前里程，可獨立於保養紀錄隨時更新）
    if "current_odometer" not in vcols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN current_odometer INTEGER NOT NULL DEFAULT 0")

    # 回填：若車輛目前里程低於保養紀錄中的最大里程，自動同步至保養最大里程
    conn.execute(
        """
        UPDATE vehicles SET current_odometer = (
            SELECT MAX(odometer) FROM records WHERE records.vehicle_id = vehicles.id
        )
        WHERE EXISTS (SELECT 1 FROM records WHERE records.vehicle_id = vehicles.id)
          AND current_odometer < (
              SELECT MAX(odometer) FROM records WHERE records.vehicle_id = vehicles.id
          )
        """
    )

    # 回填：舊車輛若尚未有保養間距設定，依其保養項目清單與車種套用預設間距
    for row in conn.execute(
        "SELECT id, type, category_list FROM vehicles "
        "WHERE maintenance_rules IS NULL OR maintenance_rules IN ('', '{}')"
    ):
        try:
            cats = json.loads(row["category_list"]) if row["category_list"] else []
        except (TypeError, json.JSONDecodeError):
            cats = []
        rules = default_maintenance_rules(cats if isinstance(cats, list) else [], row["type"])
        conn.execute(
            "UPDATE vehicles SET maintenance_rules=? WHERE id=?",
            (json.dumps(rules, ensure_ascii=False), row["id"]),
        )

    # 上述 records 表「重建」會把舊索引一併 drop 掉（SQLite 重建表不會自動保留索引），
    # 故於遷移結束後補建，避免 dashboard 全表掃描。
    conn.execute("CREATE INDEX IF NOT EXISTS idx_records_vehicle ON records (vehicle_id, odometer)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_parts_vehicle ON parts (vehicle_id, category)")

    # PWA 離線同步去重欄位（client_uuid）：確保斷線重傳不會產生重複保養紀錄或重複零件
    rcols = {r[1] for r in conn.execute("PRAGMA table_info(records)")}
    if "client_uuid" not in rcols:
        conn.execute("ALTER TABLE records ADD COLUMN client_uuid TEXT NOT NULL DEFAULT ''")
    pcols_now = {r[1] for r in conn.execute("PRAGMA table_info(parts)")}
    if "client_uuid" not in pcols_now:
        conn.execute("ALTER TABLE parts ADD COLUMN client_uuid TEXT NOT NULL DEFAULT ''")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_records_client_uuid "
        "ON records (client_uuid) WHERE client_uuid != ''"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_parts_client_uuid "
        "ON parts (client_uuid) WHERE client_uuid != ''"
    )



def _seed_default_vehicles(conn) -> None:
    # 僅在 vehicles 表完全為空時建立預設車輛，避免使用者刪除預設車後又重生
    count = conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]
    if count > 0:
        return
    for name, v_type, has_gear_oil in DEFAULT_VEHICLES:
        key = preset_key(v_type, has_gear_oil)
        rules = default_maintenance_rules(CATEGORY_PRESETS[key], v_type)
        conn.execute(
            "INSERT OR IGNORE INTO vehicles "
            "(name, type, has_gear_oil, category_list, default_spec, maintenance_rules) "
            "VALUES (?,?,?,?,?,?)",
            (name, v_type, int(has_gear_oil),
             json.dumps(CATEGORY_PRESETS[key], ensure_ascii=False), DEFAULT_SPEC[key],
             json.dumps(rules, ensure_ascii=False)),
        )


def get_setting(key: str, default: str = "") -> str:
    """讀取單一系統設定值（若不存在則回傳 default）。"""
    with db() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row and row["value"] is not None else default


def set_setting(key: str, value: str) -> None:
    """寫入或更新單一系統設定值。"""
    with db() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value or "")),
        )

