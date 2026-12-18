"""車輛模型：實體 + CRUD。"""
import json
from dataclasses import dataclass, field

from .database import db, parse_photo_list


def _parse_cc(cc) -> int:
    """排氣量（cc）解析：空 / 非數字 / 負值 → 0（未填）。"""
    try:
        return max(0, int(cc))
    except (TypeError, ValueError):
        return 0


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
    # 初登記日（車籍）：定期檢驗（車檢）到期計算的基準日
    first_reg_date: str = ""
    # 最近一次車檢完成日：有值時下次到期以此為錨點，無值時回退到初登記日首檢時程
    last_inspect_date: str = ""
    # 排氣量（cc）：機車 250cc 上下車檢分流用（0 = 未填，視為 >250cc 車檢時程）
    cc: int = 0
    maintenance_rules: dict = field(default_factory=dict)
    # 目前里程（可獨立於保養紀錄隨時更新；提醒計算取 max(此值, 最近紀錄里程)）
    current_odometer: int = 0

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
            "first_reg_date": self.first_reg_date,
            "last_inspect_date": self.last_inspect_date,
            "cc": int(self.cc or 0),
            "maintenance_rules": dict(self.maintenance_rules),
            "current_odometer": int(self.current_odometer or 0),
        }


def _parse_maintenance_rules(raw) -> dict:
    """解析 maintenance_rules JSON（{項目: {"km": int, "days": int}}），格式錯誤時回傳空 dict。"""
    if not raw:
        return {}
    if isinstance(raw, dict):
        parsed = raw
    else:
        try:
            parsed = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return {}
    if not isinstance(parsed, dict):
        return {}
    cleaned: dict = {}
    for cat, val in parsed.items():
        cat = str(cat).strip()
        if not cat or not isinstance(val, dict):
            continue
        try:
            km = max(0, int(val.get("km") or 0))
            days = max(0, int(val.get("days") or 0))
        except (TypeError, ValueError):
            continue
        cleaned[cat] = {"km": km, "days": days}
    return cleaned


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
        first_reg_date=(row["first_reg_date"] or "") if "first_reg_date" in keys else "",
        last_inspect_date=(row["last_inspect_date"] or "") if "last_inspect_date" in keys else "",
        cc=int(row["cc"] or 0) if "cc" in keys else 0,
        maintenance_rules=_parse_maintenance_rules(row["maintenance_rules"]) if "maintenance_rules" in keys else {},
        current_odometer=int(row["current_odometer"] or 0) if "current_odometer" in keys else 0,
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
        first_reg_date: str = "",
        last_inspect_date: str = "",
        cc: int = 0,
        maintenance_rules: dict | None = None,
    ) -> int:
        from config import CATEGORY_PRESETS, DEFAULT_SPEC, default_maintenance_rules, preset_key
        key = preset_key(v_type, has_gear_oil)
        rules = (
            default_maintenance_rules(CATEGORY_PRESETS[key], v_type)
            if maintenance_rules is None
            else {str(k).strip(): {"km": int(v["km"]), "days": int(v["days"])} for k, v in maintenance_rules.items() if str(k).strip()}
        )
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO vehicles "
                "(name, type, has_gear_oil, category_list, default_spec, license_plate, engine_number, manufacture_date, issue_date, first_reg_date, last_inspect_date, cc, maintenance_rules) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
                    (first_reg_date or "").strip(),
                    (last_inspect_date or "").strip(),
                    _parse_cc(cc),
                    json.dumps(rules, ensure_ascii=False),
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
        first_reg_date: str | None = None,
        last_inspect_date: str | None = None,
        cc: int | None = None,
        maintenance_rules: dict | None = None,
    ) -> None:
        existing = VehicleModel.get(vehicle_id)
        if not existing:
            return
        final_name = name.strip() if (name is not None and name.strip()) else existing.name
        final_plate = license_plate.strip() if license_plate is not None else existing.license_plate
        final_engine = engine_number.strip() if engine_number is not None else existing.engine_number
        final_mfg = manufacture_date.strip() if manufacture_date is not None else existing.manufacture_date
        final_issue = issue_date.strip() if issue_date is not None else existing.issue_date
        final_reg = first_reg_date.strip() if first_reg_date is not None else existing.first_reg_date
        final_inspect = last_inspect_date.strip() if last_inspect_date is not None else existing.last_inspect_date
        final_cc = _parse_cc(cc) if cc is not None else existing.cc

        if maintenance_rules is not None:
            rules_json = json.dumps(maintenance_rules, ensure_ascii=False)
        else:
            rules_json = None

        with db() as conn:
            if rules_json is not None:
                conn.execute(
                    "UPDATE vehicles SET name=?, has_gear_oil=?, category_list=?, default_spec=?, "
                    "license_plate=?, engine_number=?, manufacture_date=?, issue_date=?, first_reg_date=?, last_inspect_date=?, cc=?, maintenance_rules=? WHERE id=?",
                    (
                        final_name,
                        int(has_gear_oil),
                        json.dumps(category_list, ensure_ascii=False),
                        default_spec,
                        final_plate,
                        final_engine,
                        final_mfg,
                        final_issue,
                        final_reg,
                        final_inspect,
                        final_cc,
                        rules_json,
                        vehicle_id,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE vehicles SET name=?, has_gear_oil=?, category_list=?, default_spec=?, "
                    "license_plate=?, engine_number=?, manufacture_date=?, issue_date=?, first_reg_date=?, last_inspect_date=?, cc=? WHERE id=?",
                    (
                        final_name,
                        int(has_gear_oil),
                        json.dumps(category_list, ensure_ascii=False),
                        default_spec,
                        final_plate,
                        final_engine,
                        final_mfg,
                        final_issue,
                        final_reg,
                        final_inspect,
                        final_cc,
                        vehicle_id,
                    ),
                )

    @staticmethod
    def set_current_odometer(vehicle_id: int, odometer: int) -> Vehicle | None:
        """更新車輛的「目前里程」（與保養紀錄獨立）；找不到車輛時回傳 None。"""
        with db() as conn:
            cur = conn.execute(
                "UPDATE vehicles SET current_odometer=? WHERE id=?",
                (max(0, int(odometer)), vehicle_id),
            )
            if cur.rowcount == 0:
                return None
        return VehicleModel.get(vehicle_id)

    @staticmethod
    def sync_current_odometer_if_higher(vehicle_id: int, odometer: int) -> None:
        """若保養紀錄里程高於車輛目前里程，自動同步更新 vehicles.current_odometer。"""
        odo = max(0, int(odometer or 0))
        with db() as conn:
            conn.execute(
                "UPDATE vehicles SET current_odometer=? WHERE id=? AND current_odometer < ?",
                (odo, vehicle_id, odo),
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
                "DELETE FROM ai_jobs WHERE session_id IN (SELECT id FROM ai_sessions WHERE vehicle_id=?)",
                (vehicle_id,),
            )
            conn.execute(
                "DELETE FROM ai_messages WHERE session_id IN (SELECT id FROM ai_sessions WHERE vehicle_id=?)",
                (vehicle_id,),
            )
            conn.execute("DELETE FROM ai_sessions WHERE vehicle_id=?", (vehicle_id,))
            conn.execute("DELETE FROM records WHERE vehicle_id=?", (vehicle_id,))
            conn.execute("DELETE FROM parts WHERE vehicle_id=?", (vehicle_id,))
            conn.execute("DELETE FROM vehicles WHERE id=?", (vehicle_id,))