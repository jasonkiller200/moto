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
