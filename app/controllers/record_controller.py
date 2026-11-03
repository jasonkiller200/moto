"""保養紀錄業務邏輯：新增／編輯／刪除，以及照片檔案存取。"""
import os
import re

from config import MEDIA_DIR
from ..models import RecordModel


def _safe_filename(name: str) -> str:
    """去掉路徑分隔符與特殊字元，避免檔名注入與奇怪字元。"""
    base = os.path.basename(name.replace("\\", "/"))
    return re.sub(r"[^\w.\-]", "_", base) or "photo"


def _unique_photo_name(vehicle_id: int, odometer: int, date_str: str, original_name: str) -> str:
    """照片檔名：v{車ID}_{里程}_{日期}_{原檔名}；同秒重名時自動加 _2、_3 防覆蓋。"""
    stamp = date_str.replace("-", "")
    base = f"v{vehicle_id}_{odometer}_{stamp}_{_safe_filename(original_name)}"
    root, ext = os.path.splitext(base)
    candidate, n = base, 2
    while os.path.exists(os.path.join(MEDIA_DIR, candidate)):
        candidate = f"{root}_{n}{ext}"
        n += 1
    return candidate


def _remove_photo(photo_name: str) -> None:
    try:
        os.remove(os.path.join(MEDIA_DIR, os.path.basename(photo_name)))
    except OSError:
        pass


class RecordController:
    @staticmethod
    def save(vehicle_id: int, data: dict, photo, edit_id=None) -> int:
        """新增或編輯一筆紀錄。

        data: date(date 或 str) / odometer / category / oil_spec / cost / notes
        photo: 上傳的檔案（可選）。編輯時若上傳新照片會取代舊照片（並刪除舊檔），
               未上傳則保留舊照片。回傳紀錄 id。
        """
        date_val = data["date"]
        date_str = date_val.isoformat() if hasattr(date_val, "isoformat") else str(date_val)

        photo_name = ""
        if photo is not None:
            photo_name = _unique_photo_name(vehicle_id, int(data["odometer"]), date_str, photo.name)
            with open(os.path.join(MEDIA_DIR, photo_name), "wb") as f:
                f.write(photo.getvalue())

        fields = {
            "vehicle_id": vehicle_id,
            "date": date_str,
            "odometer": int(data["odometer"]),
            "category": data.get("category", ""),
            "oil_spec": data.get("oil_spec", ""),
            "cost": float(data.get("cost", 0)),
            "photo_name": photo_name,
            "notes": data.get("notes", ""),
        }

        if edit_id is not None:
            old = RecordModel.get(edit_id)
            RecordModel.update(edit_id, fields)
            if old and old.photo_name and photo is not None and old.photo_name != photo_name:
                _remove_photo(old.photo_name)  # 照片被取代，清掉舊檔
            return edit_id
        return RecordModel.create(fields)

    @staticmethod
    def delete(record_id: int) -> None:
        photo_name = RecordModel.photo_name(record_id)
        RecordModel.delete(record_id)
        if photo_name:
            _remove_photo(photo_name)