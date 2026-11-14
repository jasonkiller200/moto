"""車輛常用原廠零件庫業務邏輯：新增／編輯／刪除零件與零件圖片管理。"""
from ..models import PartModel, Part
from .record_controller import (
    _normalize_upload_list,
    remove_media_files,
     safe_filename,
    save_uploaded_file,
)


class PartController:
    @staticmethod
    def save(
        vehicle_id: int,
        data: dict,
        photos=None,
        edit_id: int | None = None,
        keep_photos: list[str] | None = None,
    ) -> tuple[Part | None, str]:
        """新增或編輯一筆常用原廠零件（支援多張零件圖片）。回傳 (Part, 錯誤訊息)。"""
        name = str(data.get("name") or "").strip()
        if not name:
            return None, "零件名稱不能為空"

        part_number = str(data.get("part_number") or "").strip()
        category = str(data.get("category") or "").strip()
        spec = str(data.get("spec") or "").strip()
        notes = str(data.get("notes") or "").strip()
        try:
            reference_price = max(0.0, float(data.get("reference_price") or 0))
        except (TypeError, ValueError):
            return None, "參考單價格式不正確"
        try:
            stock_qty = max(0, int(data.get("stock_qty") or 0))
            reorder_point = max(0, int(data.get("reorder_point") or 0))
        except (TypeError, ValueError):
            return None, "庫存數量 / 補貨門檻格式不正確（需為非負整數）"

        client_uuid = str(data.get("client_uuid") or "").strip()
        if edit_id is None and client_uuid:
            existing = PartModel.get_by_client_uuid(client_uuid)
            if existing is not None:
                return existing, ""

        old = PartModel.get(edit_id) if edit_id is not None else None
        old_photos = list(old.photo_names) if old else []

        if edit_id is not None:
            if keep_photos is not None:
                kept_set = set(keep_photos)
                retained_photos = [p for p in old_photos if p in kept_set]
            else:
                retained_photos = list(old_photos)
        else:
            retained_photos = []

        tag = safe_filename(part_number or name)[:24]
        prefix = f"part_v{vehicle_id}_{tag}"

        upload_list = _normalize_upload_list(photos)
        new_photo_names: list[str] = []
        for file_obj in upload_list:
            saved = save_uploaded_file(file_obj, prefix)
            if saved:
                new_photo_names.append(saved)

        final_photos = retained_photos + new_photo_names

        fields = {
            "vehicle_id": int(vehicle_id),
            "name": name,
            "part_number": part_number,
            "category": category,
            "spec": spec,
            "reference_price": reference_price,
            "photo_names": final_photos,
            "notes": notes,
            "stock_qty": stock_qty,
            "reorder_point": reorder_point,
            "client_uuid": client_uuid,
        }

        if edit_id is not None and old is not None:
            PartModel.update(edit_id, fields)
            removed = [p for p in old_photos if p not in set(final_photos)]
            remove_media_files(removed)
            return PartModel.get(edit_id), ""

        new_id = PartModel.create(fields)
        return PartModel.get(new_id), ""

    @staticmethod
    def delete(part_id: int) -> None:
        photos = PartModel.photo_names(part_id)
        PartModel.delete(part_id)
        if photos:
            remove_media_files(photos)

