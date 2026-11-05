"""車輛模型：實體 + CRUD。"""
import json
from dataclasses import dataclass, field

from .database import db, parse_photo_list


@dataclass
class Vehicle:
    id: int
    name: str
    type: str
    has_gear_oil: bool
    category_list: list = field(default_factory=list)
    default_spec: str = ""
    license_plate: str = ""
    engine_number: str = ""
    manufacture_date: str = ""
    issue_date: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "has_gear_oil": self.has_gear_oil,
            "category_list": list(self.category_list),
            "default_spec": self.default_spec,
            "license_plate": self.license_plate,
            "engine_number": self.engine_number,
            "manufacture_date": self.manufacture_date,
            "issue_date": self.issue_date,
        }


def _row_to_vehicle(row) -> Vehicle:
    try:
        cats = json.loads(row["category_list"]) if row["category_list"] else []
    except (TypeError, json.JSONDecodeError):
        cats = []
    if not isinstance(cats, list):
        cats = []
    keys = row.keys()
    return Vehicle(
        id=row["id"],
        name=row["name"],
        type=row["type"],
        has_gear_oil=bool(row["has_gear_oil"]),
        category_list=cats,
        default_spec=row["default_spec"] or "",
        license_plate=(row["license_plate"] or "") if "license_plate" in keys else "",
        engine_number=(row["engine_number"] or "") if "engine_number" in keys else "",
        manufacture_date=(row["manufacture_date"] or "") if "manufacture_date" in keys else "",
        issue_date=(row["issue_date"] or "") if "issue_date" in keys else "",
    )


class VehicleModel:
    @staticmethod
    def all() -> list[Vehicle]:
        with db() as conn:
            rows = conn.execute("SELECT * FROM vehicles ORDER BY id").fetchall()
        return [_row_to_vehicle(r) for r in rows]

    @staticmethod
    def get(vehicle_id: int) -> Vehicle | None:
        with db() as conn:
            row = conn.execute("SELECT * FROM vehicles WHERE id=?", (vehicle_id,)).fetchone()
        return _row_to_vehicle(row) if row else None

    @staticmethod
    def create(
        name: str,
        v_type: str,
        has_gear_oil: bool,
        license_plate: str = "",
        engine_number: str = "",
        manufacture_date: str = "",
        issue_date: str = "",
    ) -> int:
        from config import CATEGORY_PRESETS, DEFAULT_SPEC, preset_key
        key = preset_key(v_type, has_gear_oil)
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO vehicles "
                "(name, type, has_gear_oil, category_list, default_spec, license_plate, engine_number, manufacture_date, issue_date) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    name,
                    v_type,
                    int(has_gear_oil),
                    json.dumps(CATEGORY_PRESETS[key], ensure_ascii=False),
                    DEFAULT_SPEC[key],
                    (license_plate or "").strip(),
                    (engine_number or "").strip(),
                    (manufacture_date or "").strip(),
                    (issue_date or "").strip(),
                ),
            )
            return cur.lastrowid

    @staticmethod
    def update_settings(
        vehicle_id: int,
        has_gear_oil: bool,
        category_list: list,
        default_spec: str,
        name: str | None = None,
        license_plate: str | None = None,
        engine_number: str | None = None,
        manufacture_date: str | None = None,
        issue_date: str | None = None,
    ) -> None:
        existing = VehicleModel.get(vehicle_id)
        if not existing:
            return
        final_name = name.strip() if (name is not None and name.strip()) else existing.name
        final_plate = license_plate.strip() if license_plate is not None else existing.license_plate
        final_engine = engine_number.strip() if engine_number is not None else existing.engine_number
        final_mfg = manufacture_date.strip() if manufacture_date is not None else existing.manufacture_date
        final_issue = issue_date.strip() if issue_date is not None else existing.issue_date

        with db() as conn:
            conn.execute(
                "UPDATE vehicles SET name=?, has_gear_oil=?, category_list=?, default_spec=?, "
                "license_plate=?, engine_number=?, manufacture_date=?, issue_date=? WHERE id=?",
                (
                    final_name,
                    int(has_gear_oil),
                    json.dumps(category_list, ensure_ascii=False),
                    default_spec,
                    final_plate,
                    final_engine,
                    final_mfg,
                    final_issue,
                    vehicle_id,
                ),
            )

    @staticmethod
    def photo_names(vehicle_id: int) -> list[str]:
        """該車所有保養紀錄與零件庫的照片檔名（刪除車輛時一併清檔用）。"""
        photos: list[str] = []
        with db() as conn:
            rec_rows = conn.execute("SELECT photo_name FROM records WHERE vehicle_id=?", (vehicle_id,)).fetchall()
            part_rows = conn.execute("SELECT photo_name FROM parts WHERE vehicle_id=?", (vehicle_id,)).fetchall()
        for r in rec_rows:
            photos.extend(parse_photo_list(r["photo_name"]))
        for p in part_rows:
            photos.extend(parse_photo_list(p["photo_name"]))
        return photos

    @staticmethod
    def delete(vehicle_id: int) -> None:
        with db() as conn:
            conn.execute(
                "DELETE FROM ai_messages WHERE session_id IN (SELECT id FROM ai_sessions WHERE vehicle_id=?)",
                (vehicle_id,),
            )
            conn.execute("DELETE FROM ai_sessions WHERE vehicle_id=?", (vehicle_id,))
            conn.execute("DELETE FROM records WHERE vehicle_id=?", (vehicle_id,))
            conn.execute("DELETE FROM parts WHERE vehicle_id=?", (vehicle_id,))
            conn.execute("DELETE FROM vehicles WHERE id=?", (vehicle_id,))
