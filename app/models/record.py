"""保養紀錄模型：實體 + CRUD（支援單次保養多張照片、多項目保養清單）。"""
from dataclasses import dataclass, field
from datetime import date

from .database import db, parse_photo_list, dump_photo_list, parse_item_list, dump_item_list


@dataclass
class Record:
    id: int
    vehicle_id: int
    date: str
    odometer: int
    oil_spec: str
    cost: float
    # 單次保養可涵蓋多項目（如一次換機油＋調胎壓），依勾選順序儲存
    categories: list[str] = field(default_factory=list)
    photo_names: list[str] = field(default_factory=list)
    notes: str = ""
    client_uuid: str = ""

    @property
    def category(self) -> str:
        """向下相容：回傳第一個保養項目（無項目時回傳空字串）。"""
        return self.categories[0] if self.categories else ""

    @property
    def photo_name(self) -> str:
        """向下相容：回傳第一張照片檔名（無照片時回傳空字串）。"""
        return self.photo_names[0] if self.photo_names else ""

    @property
    def date_obj(self) -> date:
        return date.fromisoformat(self.date)

    @property
    def label(self) -> str:
        cat_text = "、".join(self.categories) or "未分類"
        return f"{self.date}｜{cat_text}｜{self.odometer} km"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "vehicle_id": self.vehicle_id,
            "date": self.date,
            "odometer": self.odometer,
            "category": self.category,
            "categories": list(self.categories),
            "oil_spec": self.oil_spec,
            "cost": self.cost,
            "photo_names": list(self.photo_names),
            "photo_urls": [f"/media/{p}" for p in self.photo_names],
            "notes": self.notes,
            "label": self.label,
            "client_uuid": self.client_uuid,
        }


def _to_record(row) -> Record:
    keys = row.keys()
    return Record(
        id=row["id"],
        vehicle_id=row["vehicle_id"],
        date=row["date"],
        odometer=int(row["odometer"]),
        oil_spec=row["oil_spec"] or "",
        cost=float(row["cost"] or 0),
        categories=parse_item_list(row["category"]),
        photo_names=parse_photo_list(row["photo_name"]),
        notes=row["notes"] or "",
        client_uuid=(row["client_uuid"] or "") if "client_uuid" in keys else "",
    )


def _resolve_photos_field(fields: dict) -> str:
    if "photo_names" in fields:
        return dump_photo_list(fields["photo_names"])
    raw = fields.get("photo_name", "")
    if isinstance(raw, list):
        return dump_photo_list(raw)
    return dump_photo_list(parse_photo_list(raw))


def _resolve_categories_field(fields: dict) -> str:
    """優先使用 categories 清單；否則以舊版 category 單一字串（可含、/, 分隔多項）解析。"""
    if fields.get("categories") is not None:
        return dump_item_list(fields["categories"])
    raw = fields.get("category", "")
    if isinstance(raw, list):
        return dump_item_list(raw)
    return dump_item_list(parse_item_list(raw))


class RecordModel:
    @staticmethod
    def get(record_id: int) -> Record | None:
        with db() as conn:
            row = conn.execute("SELECT * FROM records WHERE id=?", (record_id,)).fetchone()
        return _to_record(row) if row else None

    @staticmethod
    def get_by_client_uuid(client_uuid: str) -> Record | None:
        token = str(client_uuid or "").strip()
        if not token:
            return None
        with db() as conn:
            row = conn.execute("SELECT * FROM records WHERE client_uuid=?", (token,)).fetchone()
        return _to_record(row) if row else None

    @staticmethod
    def for_vehicle(vehicle_id: int) -> list[Record]:
        with db() as conn:
            rows = conn.execute(
                "SELECT * FROM records WHERE vehicle_id=? ORDER BY odometer DESC, date DESC, id DESC",
                (vehicle_id,),
            ).fetchall()
        return [_to_record(r) for r in rows]

    @staticmethod
    def latest_odometer(vehicle_id: int) -> int | None:
        with db() as conn:
            row = conn.execute(
                "SELECT MAX(odometer) AS m FROM records WHERE vehicle_id=?", (vehicle_id,)
            ).fetchone()
        return int(row["m"]) if row and row["m"] is not None else None

    @staticmethod
    def create(fields: dict) -> int:
        photo_col = _resolve_photos_field(fields)
        cat_col = _resolve_categories_field(fields)
        client_uuid = str(fields.get("client_uuid") or "").strip()
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO records (vehicle_id, date, odometer, category, oil_spec, cost, photo_name, notes, client_uuid) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    fields["vehicle_id"],
                    fields["date"],
                    int(fields["odometer"]),
                    cat_col,
                    fields.get("oil_spec", ""),
                    float(fields.get("cost", 0)),
                    photo_col,
                    fields.get("notes", ""),
                    client_uuid,
                ),
            )
            return cur.lastrowid

    @staticmethod
    def update(record_id: int, fields: dict) -> None:
        photo_col = _resolve_photos_field(fields)
        cat_col = _resolve_categories_field(fields)
        with db() as conn:
            conn.execute(
                "UPDATE records SET vehicle_id=?, date=?, odometer=?, category=?, oil_spec=?, cost=?, "
                "photo_name=?, notes=? WHERE id=?",
                (
                    fields["vehicle_id"],
                    fields["date"],
                    int(fields["odometer"]),
                    cat_col,
                    fields.get("oil_spec", ""),
                    float(fields.get("cost", 0)),
                    photo_col,
                    fields.get("notes", ""),
                    record_id,
                ),
            )

    @staticmethod
    def photo_names(record_id: int) -> list[str]:
        rec = RecordModel.get(record_id)
        return list(rec.photo_names) if rec else []

    @staticmethod
    def delete(record_id: int) -> None:
        with db() as conn:
            conn.execute("DELETE FROM records WHERE id=?", (record_id,))


def compute_due_items(
    records: list[Record],
    maintenance_rules: dict,
    latest_odometer: int,
    today: date | None = None,
) -> list[dict]:
    """計算各保養項目的到期提醒狀態（ok / soon / overdue）。

    對每個「已啟用提醒」（km 或 days 間距 > 0）且有過保養紀錄的項目：
    - km_since = 目前里程 − 該項目最近一次保養里程
    - days_since = 今天 − 該項目最近一次保養日期
    - overdue：任一維度已達間距；soon：任一維度已達 80%；其餘為 ok。
    回傳依 overdue → soon → ok 排序的清單。
    """
    today = today or date.today()
    latest_odo = max(0, int(latest_odometer or 0))
    rank = {"overdue": 0, "soon": 1, "ok": 2}
    items: list[dict] = []

    for cat, rule in (maintenance_rules or {}).items():
        if not isinstance(rule, dict):
            continue
        try:
            km_interval = max(0, int(rule.get("km") or 0))
            day_interval = max(0, int(rule.get("days") or 0))
        except (TypeError, ValueError):
            continue
        if km_interval <= 0 and day_interval <= 0:
            continue  # 該項目未啟用提醒

        last = None
        for r in records:
            if cat not in r.categories:
                continue
            if last is None or (r.odometer, r.date) > (last.odometer, last.date):
                last = r
        if last is None:
            continue  # 尚無該項目紀錄，無基準可提醒

        km_since = max(0, latest_odo - last.odometer)
        days_since = max(0, (today - last.date_obj).days)
        overdue = (
            (km_interval > 0 and km_since >= km_interval)
            or (day_interval > 0 and days_since >= day_interval)
        )
        soon = (not overdue) and (
            (km_interval > 0 and km_since >= km_interval * 0.8)
            or (day_interval > 0 and days_since >= day_interval * 0.8)
        )
        items.append({
            "category": cat,
            "km_interval": km_interval,
            "day_interval": day_interval,
            "last_date": last.date,
            "last_odometer": last.odometer,
            "km_since": km_since,
            "days_since": days_since,
            "status": "overdue" if overdue else "soon" if soon else "ok",
        })

    items.sort(key=lambda it: (rank[it["status"]], it["category"]))
    return items
