"""車輛業務邏輯：新增、修改設定、刪除（含其紀錄與照片檔案）。"""
import os

from config import MEDIA_DIR
from ..models import VehicleModel


class VehicleController:
    @staticmethod
    def add(name: str, v_type: str, has_gear_oil: bool) -> str:
        """回傳錯誤訊息；空字串代表成功。"""
        name = name.strip()
        if not name:
            return "車輛名稱不能為空"
        existing = {v.name for v in VehicleModel.all()}
        if name in existing:
            return f"車輛【{name}】已存在"
        VehicleModel.create(name, v_type, has_gear_oil)
        return ""

    @staticmethod
    def update_settings(vehicle_id: int, has_gear_oil: bool, category_list: list, default_spec: str) -> str:
        if not category_list:
            return "保養項目清單不能為空"
        VehicleModel.update_settings(vehicle_id, has_gear_oil, category_list, default_spec.strip())
        return ""

    @staticmethod
    def delete(vehicle_id: int) -> None:
        photos = VehicleModel.photo_names(vehicle_id)
        VehicleModel.delete(vehicle_id)
        for p in photos:
            try:
                os.remove(os.path.join(MEDIA_DIR, os.path.basename(p)))
            except OSError:
                pass