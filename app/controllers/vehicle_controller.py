"""車輛業務邏輯：新增、修改設定、刪除（含其保養紀錄、原廠零件庫與所有照片檔案）。"""
from ..models import VehicleModel
from .record_controller import remove_media_files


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
    ) -> tuple[int | None, str]:
        """回傳 (新車 id, 錯誤訊息)；空字串代表成功。"""
        name = (name or "").strip()
        if not name:
            return None, "車輛名稱不能為空"
        existing = {v.name for v in VehicleModel.all()}
        if name in existing:
            return None, f"車輛【{name}】已存在"
        vid = VehicleModel.create(
            name=name,
            v_type=v_type,
            has_gear_oil=bool(has_gear_oil and v_type == "機車"),
            license_plate=(license_plate or "").strip(),
            engine_number=(engine_number or "").strip(),
            manufacture_date=(manufacture_date or "").strip(),
            issue_date=(issue_date or "").strip(),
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
            vehicle_id=vehicle_id,
            has_gear_oil=bool(has_gear_oil and vehicle.type == "機車"),
            category_list=cleaned_cats,
            default_spec=(default_spec or "").strip(),
            name=new_name,
            license_plate=license_plate,
            engine_number=engine_number,
            manufacture_date=manufacture_date,
            issue_date=issue_date,
        )
        return ""

    @staticmethod
    def delete(vehicle_id: int) -> None:
        photos = VehicleModel.photo_names(vehicle_id)
        VehicleModel.delete(vehicle_id)
        if photos:
            remove_media_files(photos)
