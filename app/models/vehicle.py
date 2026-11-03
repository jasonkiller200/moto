"""車輛模型：實體 + CRUD。"""
import json
from dataclasses import dataclass, field

from .database import db


@dataclass
class Vehicle:
    id: int
    name: str
    type: str
    has_gear_oil: bool
    category_list: list = field(default_factory=list)
    default_spec: str = ""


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
    def all() -> list:
        with db() as conn:
            rows = conn.execute("SELECT * FROM vehicles ORDER BY id").fetchall()
        return [_row_to_vehicle(r) for r in rows]

    @staticmethod
    def get(vehicle_id: int):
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
    def update_settings(vehicle_id: int, has_gear_oil: bool, category_list: list, default_spec: str) -> None:
        with db() as conn:
            conn.execute(
                "UPDATE vehicles SET has_gear_oil=?, category_list=?, default_spec=? WHERE id=?",
                (int(has_gear_oil), json.dumps(category_list, ensure_ascii=False), default_spec, vehicle_id),
            )

    @staticmethod
    def photo_names(vehicle_id: int) -> list:
        """該車所有紀錄的照片檔名（刪除車輛時一併清檔用）。"""
        with db() as conn:
            rows = conn.execute("SELECT photo_name FROM records WHERE vehicle_id=?", (vehicle_id,)).fetchall()
        return [r["photo_name"] for r in rows if r["photo_name"]]

    @staticmethod
    def delete(vehicle_id: int) -> None:
        with db() as conn:
            conn.execute("DELETE FROM records WHERE vehicle_id=?", (vehicle_id,))
            conn.execute("DELETE FROM vehicles WHERE id=?", (vehicle_id,))