"""車輛業務邏輯：新增、修改設定、刪除（含其保養紀錄、原廠零件庫與所有照片檔案）。"""
from ..models import VehicleModel
from .record_controller import remove_media_files


class VehicleController:
    @staticmethod
    def add(name: str, v_type: str, has_gear_oil: bool) -> tuple[int | None, str]:
        """回傳 (新車 id, 錯誤訊息)；空字串代表成功。"""
        name = (name or "").strip()
        if not name:
            return None, "車輛名稱不能為空"
        existing = {v.name for v in VehicleModel.all()}
        if name in existing:
            return None, f"車輛【{name}】已存在"
        vid = VehicleModel.create(name, v_type, bool(has_gear_oil and v_type == "機車"))
        return vid, ""

    @staticmethod
    def update_settings(
        vehicle_id: int,
        has_gear_oil: bool,
        category_list: list,
        default_spec: str,
        name: str | None = None,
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

        VehicleModel.update_settings(
            vehicle_id,
            bool(has_gear_oil and vehicle.type == "機車"),
            cleaned_cats,
            (default_spec or "").strip(),
            name=new_name,
        )
        return ""

    @staticmethod
    def delete(vehicle_id: int) -> None:
        photos = VehicleModel.photo_names(vehicle_id)
        VehicleModel.delete(vehicle_id)
        if photos:
            remove_media_files(photos)
