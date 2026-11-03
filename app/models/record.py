"""保養紀錄模型：實體 + CRUD。"""
from dataclasses import dataclass
from datetime import date

from .database import db


@dataclass
class Record:
    id: int
    vehicle_id: int
    date: str
    odometer: int
    category: str
    oil_spec: str
    cost: float
    photo_name: str
    notes: str

    @property
    def date_obj(self) -> date:
        return date.fromisoformat(self.date)

    @property
    def label(self) -> str:
        return f"{self.date}｜{self.category}｜{self.odometer} km"


def _to_record(row) -> Record:
    return Record(
        id=row["id"],
        vehicle_id=row["vehicle_id"],
        date=row["date"],
        odometer=int(row["odometer"]),
        category=row["category"] or "",
        oil_spec=row["oil_spec"] or "",
        cost=float(row["cost"] or 0),
        photo_name=row["photo_name"] or "",
        notes=row["notes"] or "",
    )


class RecordModel:
    @staticmethod
    def get(record_id: int):
        with db() as conn:
            row = conn.execute("SELECT * FROM records WHERE id=?", (record_id,)).fetchone()
        return _to_record(row) if row else None

    @staticmethod
    def for_vehicle(vehicle_id: int) -> list:
        with db() as conn:
            rows = conn.execute(
                "SELECT * FROM records WHERE vehicle_id=? ORDER BY odometer DESC, id DESC",
                (vehicle_id,),
            ).fetchall()
        return [_to_record(r) for r in rows]

    @staticmethod
    def latest_odometer(vehicle_id: int):
        with db() as conn:
            row = conn.execute(
                "SELECT MAX(odometer) AS m FROM records WHERE vehicle_id=?", (vehicle_id,)
            ).fetchone()
        return int(row["m"]) if row and row["m"] is not None else None

    @staticmethod
    def create(fields: dict) -> int:
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO records (vehicle_id, date, odometer, category, oil_spec, cost, photo_name, notes) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (fields["vehicle_id"], fields["date"], int(fields["odometer"]), fields.get("category", ""),
                 fields.get("oil_spec", ""), float(fields.get("cost", 0)),
                 fields.get("photo_name", ""), fields.get("notes", "")),
            )
            return cur.lastrowid

    @staticmethod
    def update(record_id: int, fields: dict) -> None:
        with db() as conn:
            conn.execute(
                "UPDATE records SET vehicle_id=?, date=?, odometer=?, category=?, oil_spec=?, cost=?, "
                "photo_name=?, notes=? WHERE id=?",
                (fields["vehicle_id"], fields["date"], int(fields["odometer"]), fields.get("category", ""),
                 fields.get("oil_spec", ""), float(fields.get("cost", 0)),
                 fields.get("photo_name", ""), fields.get("notes", ""), record_id),
            )

    @staticmethod
    def photo_name(record_id: int) -> str:
        rec = RecordModel.get(record_id)
        return rec.photo_name if rec else ""

    @staticmethod
    def delete(record_id: int) -> None:
        with db() as conn:
            conn.execute("DELETE FROM records WHERE id=?", (record_id,))