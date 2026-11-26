"""車輛業務邏輯：新增、修改設定、刪除（含其保養紀錄、原廠零件庫與所有照片檔案）。"""
import json

from ..models import VehicleModel
from ..models.database import db
from .record_controller import remove_media_files


def _clean_maintenance_rules(raw) -> dict:
    """驗證並整理前端傳入的保養間距設定 {項目: {"km": int, "days": int}}。格式不合法時丟 ValueError。"""
    if not isinstance(raw, dict):
        raise ValueError("保養間距設定格式不正確")
    cleaned: dict = {}
    for cat, val in raw.items():
        cat = str(cat).strip()
        if not cat:
            continue
        if not isinstance(val, dict):
            raise ValueError(f"保養項目【{cat}】的間距格式不正確")
        try:
            km = int(val.get("km") or 0)
            days = int(val.get("days") or 0)
        except (TypeError, ValueError):
            raise ValueError(f"保養項目【{cat}】的間距必須為整數") from None
        if km < 0 or days < 0:
            raise ValueError("保養間距必須為非負整數")
        cleaned[cat] = {"km": km, "days": days}
    return cleaned


class VehicleController:
    @staticmethod
    def add(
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
    ) -> tuple[int | None, str]:
        """回傳 (新車 id, 錯誤訊息)；空字串代表成功。"""
        name = (name or "").strip()
        if not name:
            return None, "車輛名稱不能為空"
        existing = {v.name for v in VehicleModel.all()}
        if name in existing:
            return None, f"車輛【{name}】已存在"

        # maintenance_rules 為 None 時，VehicleModel.create 會依車種預設保養項目套用 default_maintenance_rules
        try:
            rules = _clean_maintenance_rules(maintenance_rules) if maintenance_rules is not None else None
        except ValueError as e:
            return None, str(e)
        vid = VehicleModel.create(
            name=name,
            v_type=v_type,
            has_gear_oil=bool(has_gear_oil and v_type == "機車"),
            license_plate=(license_plate or "").strip(),
            engine_number=(engine_number or "").strip(),
            manufacture_date=(manufacture_date or "").strip(),
            issue_date=(issue_date or "").strip(),
            first_reg_date=(first_reg_date or "").strip(),
            last_inspect_date=(last_inspect_date or "").strip(),
            cc=cc,
            maintenance_rules=rules,
        )
        return vid, ""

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
    ) -> str:
        vehicle = VehicleModel.get(vehicle_id)
        if not vehicle:
            return "找不到該車輛"
        cleaned_cats = [str(c).strip() for c in (category_list or []) if str(c).strip()]
        if not cleaned_cats:
            return "保養項目清單不能為空"

        new_name = (name or "").strip() if name is not None else vehicle.name
        if not new_name:
            return "車輛名稱不能為空"
        existing = {v.name for v in VehicleModel.all() if v.id != vehicle_id}
        if new_name in existing:
            return f"車輛名稱【{new_name}】已被其他車輛使用"

        try:
            rules = _clean_maintenance_rules(maintenance_rules) if maintenance_rules is not None else None
        except ValueError as e:
            return str(e)

        VehicleModel.update_settings(
            vehicle_id=vehicle_id,
            has_gear_oil=bool(has_gear_oil and vehicle.type == "機車"),
            category_list=cleaned_cats,
            default_spec=(default_spec or "").strip(),
            name=new_name,
            license_plate=license_plate,
            engine_number=engine_number,
            manufacture_date=manufacture_date,
            issue_date=issue_date,
            first_reg_date=first_reg_date,
            last_inspect_date=last_inspect_date,
            cc=cc,
            maintenance_rules=rules,
        )
        return ""

    @staticmethod
    def _ai_attachment_names(vehicle_id: int) -> list[str]:
        """該車所有 AI 對話訊息的附件檔名（刪除車輛時一併清檔用）。"""
        names: list[str] = []
        with db() as conn:
            rows = conn.execute(
                "SELECT attachments FROM ai_messages WHERE session_id IN "
                "(SELECT id FROM ai_sessions WHERE vehicle_id=?)",
                (vehicle_id,),
            ).fetchall()
        for r in rows:
            try:
                items = json.loads(r["attachments"] or "[]")
            except (TypeError, ValueError):
                continue
            for it in items:
                if isinstance(it, dict) and it.get("filename"):
                    names.append(it["filename"])
        return names

    @staticmethod
    def delete(vehicle_id: int) -> None:
        photos = VehicleModel.photo_names(vehicle_id)
        ai_photos = VehicleController._ai_attachment_names(vehicle_id)
        VehicleModel.delete(vehicle_id)
        if photos:
            remove_media_files(photos)
        if ai_photos:
            remove_media_files(ai_photos)