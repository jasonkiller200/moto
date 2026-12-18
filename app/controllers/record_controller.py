"""保養紀錄業務邏輯：新增／編輯／刪除，以及單次保養多張照片檔案存取與清理。"""
import math
import os
import re
import sqlite3
import uuid
from datetime import date

from config import MEDIA_DIR
from ..models import RecordModel, Record, VehicleModel

# 保養照片／零件照片僅允許圖片格式（防範上傳 .html/.svg 等可執行內容造成儲存型 XSS）
ALLOWED_MEDIA_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}


def _check_media_extension(orig_name: str) -> None:
    ext = os.path.splitext(orig_name or "")[1].lower()
    if ext not in ALLOWED_MEDIA_EXTS:
        raise ValueError(f"不支援的檔案類型「{orig_name}」（僅限圖片 JPG / PNG / WebP / BMP / GIF）")


def safe_filename(name: str) -> str:
    """去掉路徑分隔符與特殊字元，避免檔名注入與奇怪字元。"""
    base = os.path.basename((name or "").replace("\\", "/"))
    return re.sub(r"[^\w.\-]", "_", base) or "photo.jpg"


def unique_media_name(prefix: str, original_name: str) -> str:
    """產生不重複的媒體檔名：{prefix}_{短隨機碼}_{原檔名}；避免併發上傳同名撞檔。"""
    os.makedirs(MEDIA_DIR, exist_ok=True)
    token = uuid.uuid4().hex[:6]
    base = f"{prefix}_{token}_{safe_filename(original_name)}"
    root, ext = os.path.splitext(base)
    if not ext:
        ext = ".jpg"
        base = f"{root}{ext}"
    candidate, n = base, 2
    while os.path.exists(os.path.join(MEDIA_DIR, candidate)):
        candidate = f"{root}_{n}{ext}"
        n += 1
    return candidate


def save_uploaded_file(file_obj, prefix: str) -> str | None:
    """將上傳檔案物件（支援 Flask FileStorage 或具備 getvalue/read 之物件）寫入 MEDIA_DIR，回傳檔名。"""
    if file_obj is None:
        return None
    orig_name = getattr(file_obj, "filename", None) or getattr(file_obj, "name", None) or ""
    if not orig_name:
        return None
    _check_media_extension(orig_name)
    target_name = unique_media_name(prefix, orig_name)
    target_path = os.path.join(MEDIA_DIR, target_name)
    if hasattr(file_obj, "save") and callable(file_obj.save):
        file_obj.save(target_path)
    elif hasattr(file_obj, "getvalue") and callable(file_obj.getvalue):
        with open(target_path, "wb") as f:
            f.write(file_obj.getvalue())
    elif hasattr(file_obj, "read") and callable(file_obj.read):
        with open(target_path, "wb") as f:
            f.write(file_obj.read())
    else:
        return None
    return target_name


def remove_media_files(filenames: list[str] | str) -> None:
    """安全刪除 MEDIA_DIR 下的指定檔案清單。"""
    if isinstance(filenames, str):
        filenames = [filenames] if filenames else []
    for name in filenames:
        if not name:
            continue
        try:
            os.remove(os.path.join(MEDIA_DIR, os.path.basename(name)))
        except OSError:
            pass


def _normalize_upload_list(photos) -> list:
    if photos is None:
        return []
    if isinstance(photos, (list, tuple)):
        return [p for p in photos if p is not None and (getattr(p, "filename", None) or getattr(p, "name", None))]
    if getattr(photos, "filename", None) or getattr(photos, "name", None):
        return [photos]
    return []


class RecordController:
    @staticmethod
    def save(
        vehicle_id: int,
        data: dict,
        photos=None,
        edit_id: int | None = None,
        keep_photos: list[str] | None = None,
    ) -> Record:
        """新增或編輯一筆保養紀錄（支援多張照片上傳、保留/刪除舊照片並追加新照片）。"""
        date_val = data.get("date") or ""
        date_str = date_val.isoformat() if hasattr(date_val, "isoformat") else str(date_val).strip()
        if not date_str:
            raise ValueError("保養日期不能為空")
        try:
            date.fromisoformat(date_str)
        except (TypeError, ValueError):
            raise ValueError("保養日期格式不正確（需 YYYY-MM-DD）") from None

        odometer = int(data.get("odometer") or 0)
        if odometer < 0:
            raise ValueError("里程數不能為負數")

        try:
            cost = float(data.get("cost") or 0)
        except (TypeError, ValueError):
            raise ValueError("花費金額格式不正確") from None
        if not math.isfinite(cost) or cost < 0:
            raise ValueError("花費金額不能為負數或無效數值")

        client_uuid = str(data.get("client_uuid") or "").strip()
        # PWA 離線佇列去重：若同一組 client_uuid 已儲存過，直接回傳既有紀錄（不重複寫照片與資料列）
        if edit_id is None and client_uuid:
            existing = RecordModel.get_by_client_uuid(client_uuid)
            if existing is not None:
                return existing

        old = RecordModel.get(edit_id) if edit_id is not None else None
        if edit_id is not None and old is None:
            raise LookupError("找不到該筆保養紀錄")
        old_photos = list(old.photo_names) if old else []

        # 先驗證整批上傳檔案副檔名，再寫入磁碟，避免部分寫入留下孤兒檔
        upload_list = _normalize_upload_list(photos)
        for file_obj in upload_list:
            orig_name = getattr(file_obj, "filename", None) or getattr(file_obj, "name", None) or ""
            if orig_name:
                _check_media_extension(orig_name)

        stamp = date_str.replace("-", "")
        prefix = f"v{vehicle_id}_{odometer}_{stamp}"

        # 決定保留哪些舊照片
        if edit_id is not None:
            if keep_photos is not None:
                kept_set = set(keep_photos)
                retained_photos = [p for p in old_photos if p in kept_set]
            else:
                retained_photos = list(old_photos)
        else:
            retained_photos = []

        # 寫入新上傳的照片（可多張）
        new_photo_names: list[str] = []
        try:
            for file_obj in upload_list:
                saved = save_uploaded_file(file_obj, prefix)
                if saved:
                    new_photo_names.append(saved)

            final_photos = retained_photos + new_photo_names

            # 保養項目：優先用 categories 清單（單次保養多項目）；舊版單一 category 字串以、/, 分隔
            if data.get("categories") is not None:
                cat_list = [str(c).strip() for c in data["categories"] if str(c).strip()]
            else:
                raw_cat = str(data.get("category") or "")
                cat_list = [c.strip() for c in re.split(r"[、,，;；]", raw_cat) if c.strip()]

            fields = {
                "vehicle_id": int(vehicle_id),
                "date": date_str,
                "odometer": odometer,
                "categories": cat_list,
                "oil_spec": str(data.get("oil_spec") or "").strip(),
                "cost": cost,
                "photo_names": final_photos,
                "notes": str(data.get("notes") or "").strip(),
                "client_uuid": client_uuid,
            }

            if edit_id is not None and old is not None:
                RecordModel.update(edit_id, fields)
                # 若調低里程或切換車輛，且原本車輛目前里程正好等於舊紀錄里程，重新校準
                if odometer < old.odometer or int(vehicle_id) != old.vehicle_id:
                    old_v = VehicleModel.get(old.vehicle_id)
                    if old_v and old_v.current_odometer == old.odometer:
                        VehicleModel.set_current_odometer(old.vehicle_id, RecordModel.latest_odometer(old.vehicle_id) or 0)
                VehicleModel.sync_current_odometer_if_higher(int(vehicle_id), odometer)
                # 清理被使用者移除的舊照片實體檔
                removed = [p for p in old_photos if p not in set(final_photos)]
                remove_media_files(removed)
                return RecordModel.get(edit_id)

            try:
                new_id = RecordModel.create(fields)
            except sqlite3.IntegrityError:
                if client_uuid:
                    dup = RecordModel.get_by_client_uuid(client_uuid)
                    if dup is not None:
                        remove_media_files(new_photo_names)
                        return dup
                raise
            VehicleModel.sync_current_odometer_if_higher(int(vehicle_id), odometer)
            return RecordModel.get(new_id)
        except Exception:
            if new_photo_names:
                remove_media_files(new_photo_names)
            raise

    @staticmethod
    def delete(record_id: int) -> None:
        old = RecordModel.get(record_id)
        photos = list(old.photo_names) if old else []
        RecordModel.delete(record_id)
        if old:
            v = VehicleModel.get(old.vehicle_id)
            if v and v.current_odometer == old.odometer:
                VehicleModel.set_current_odometer(old.vehicle_id, RecordModel.latest_odometer(old.vehicle_id) or 0)
        if photos:
            remove_media_files(photos)
