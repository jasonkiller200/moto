"""保養紀錄模型：實體 + CRUD（支援單次保養多張照片）。"""
from dataclasses import dataclass, field
from datetime import date

from .database import db, parse_photo_list, dump_photo_list


@dataclass
class Record:
    id: int
    vehicle_id: int
    date: str
    odometer: int
    category: str
    oil_spec: str
    cost: float
    photo_names: list[str] = field(default_factory=list)
    notes: str = ""

    @property
    def photo_name(self) -> str:
        """向下相容：回傳第一張照片檔名（無照片時回傳空字串）。"""
        return self.photo_names[0] if self.photo_names else ""

    @property
    def date_obj(self) -> date:
        return date.fromisoformat(self.date)

    @property
    def label(self) -> str:
        return f"{self.date}｜{self.category}｜{self.odometer} km"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "vehicle_id": self.vehicle_id,
            "date": self.date,
            "odometer": self.odometer,
            "category": self.category,
            "oil_spec": self.oil_spec,
            "cost": self.cost,
            "photo_names": list(self.photo_names),
            "photo_urls": [f"/media/{p}" for p in self.photo_names],
            "notes": self.notes,
            "label": self.label,
        }


def _to_record(row) -> Record:
    return Record(
        id=row["id"],
        vehicle_id=row["vehicle_id"],
        date=row["date"],
        odometer=int(row["odometer"]),
        category=row["category"] or "",
        oil_spec=row["oil_spec"] or "",
        cost=float(row["cost"] or 0),
        photo_names=parse_photo_list(row["photo_name"]),
        notes=row["notes"] or "",
    )


def _resolve_photos_field(fields: dict) -> str:
    if "photo_names" in fields:
        return dump_photo_list(fields["photo_names"])
    raw = fields.get("photo_name", "")
    if isinstance(raw, list):
        return dump_photo_list(raw)
    return dump_photo_list(parse_photo_list(raw))


class RecordModel:
    @staticmethod
    def get(record_id: int) -> Record | None:
        with db() as conn:
            row = conn.execute("SELECT * FROM records WHERE id=?", (record_id,)).fetchone()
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
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO records (vehicle_id, date, odometer, category, oil_spec, cost, photo_name, notes) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    fields["vehicle_id"],
                    fields["date"],
                    int(fields["odometer"]),
                    fields.get("category", ""),
                    fields.get("oil_spec", ""),
                    float(fields.get("cost", 0)),
                    photo_col,
                    fields.get("notes", ""),
                ),
            )
            return cur.lastrowid

    @staticmethod
    def update(record_id: int, fields: dict) -> None:
        photo_col = _resolve_photos_field(fields)
        with db() as conn:
            conn.execute(
                "UPDATE records SET vehicle_id=?, date=?, odometer=?, category=?, oil_spec=?, cost=?, "
                "photo_name=?, notes=? WHERE id=?",
                (
                    fields["vehicle_id"],
                    fields["date"],
                    int(fields["odometer"]),
                    fields.get("category", ""),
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
            if r.category != cat:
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
