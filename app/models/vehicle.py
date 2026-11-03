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

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "has_gear_oil": self.has_gear_oil,
            "category_list": list(self.category_list),
            "default_spec": self.default_spec,
        }


def _row_to_vehicle(row) -> Vehicle:
    try:
        cats = json.loads(row["category_list"]) if row["category_list"] else []
    except (TypeError, json.JSONDecodeError):
        cats = []
    if not isinstance(cats, list):
        cats = []
    return Vehicle(
        id=row["id"],
        name=row["name"],
        type=row["type"],
        has_gear_oil=bool(row["has_gear_oil"]),
        category_list=cats,
        default_spec=row["default_spec"] or "",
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
    def create(name: str, v_type: str, has_gear_oil: bool) -> int:
        from config import CATEGORY_PRESETS, DEFAULT_SPEC, preset_key
        key = preset_key(v_type, has_gear_oil)
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO vehicles (name, type, has_gear_oil, category_list, default_spec) VALUES (?,?,?,?,?)",
                (name, v_type, int(has_gear_oil),
                 json.dumps(CATEGORY_PRESETS[key], ensure_ascii=False), DEFAULT_SPEC[key]),
            )
            return cur.lastrowid

    @staticmethod
    def update_settings(
        vehicle_id: int,
        has_gear_oil: bool,
        category_list: list,
        default_spec: str,
        name: str | None = None,
    ) -> None:
        with db() as conn:
            if name is not None and name.strip():
                conn.execute(
                    "UPDATE vehicles SET name=?, has_gear_oil=?, category_list=?, default_spec=? WHERE id=?",
                    (name.strip(), int(has_gear_oil), json.dumps(category_list, ensure_ascii=False), default_spec, vehicle_id),
                )
            else:
                conn.execute(
                    "UPDATE vehicles SET has_gear_oil=?, category_list=?, default_spec=? WHERE id=?",
                    (int(has_gear_oil), json.dumps(category_list, ensure_ascii=False), default_spec, vehicle_id),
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
            conn.execute("DELETE FROM records WHERE vehicle_id=?", (vehicle_id,))
            conn.execute("DELETE FROM parts WHERE vehicle_id=?", (vehicle_id,))
            conn.execute("DELETE FROM vehicles WHERE id=?", (vehicle_id,))
