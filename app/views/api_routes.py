"""RESTful JSON API 路由（Flask Views 層，負責解析請求並呼叫 Controllers / Models）。"""
import csv
import io
import json
import os
import re
from datetime import datetime
from urllib.parse import quote

from flask import Blueprint, Response, jsonify, render_template, request, send_file

from config import CATEGORY_PRESETS, DEFAULT_SPEC, VEHICLE_TYPES
from ..controllers import (
    AiController,
    BackupController,
    PartController,
    RecordController,
    VehicleController,
)
from ..models import PartModel, RecordModel, VehicleModel, compute_due_items, inspection_status

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _json_dict() -> dict | None:
    """安全解析 JSON 請求主體；非 dict（如陣列或純量）時回傳 None。"""
    payload = request.get_json(silent=True)
    if payload is None:
        return {}
    return payload if isinstance(payload, dict) else None


def _parse_categories(raw_cats, legacy_cat=None, fallback: list[str] | None = None) -> list[str]:
    """統一解析保養項目：優先 categories（JSON 陣列或分隔字串），空值時退回 legacy_cat 或 fallback。"""
    parsed = _parse_keep_photos(raw_cats) if raw_cats is not None and str(raw_cats).strip() != "" else None
    if parsed is not None:
        # 非 JSON 字串可能含中文分隔符（、，；）
        if isinstance(raw_cats, str) and not raw_cats.strip().startswith("["):
            return [c.strip() for c in re.split(r"[、,，;；]", raw_cats) if c.strip()]
        return parsed
    if legacy_cat is not None and str(legacy_cat).strip():
        return [c.strip() for c in re.split(r"[、,，;；]", str(legacy_cat)) if c.strip()]
    return list(fallback) if fallback is not None else []


def _csv_safe(val) -> str:
    """防範 Excel CSV 公式注入（開頭為 =, +, -, @, tab, CR 時加前導單引號）。"""
    text = str(val if val is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _parse_keep_photos(raw_val) -> list[str] | None:
    if raw_val is None:
        return None
    if isinstance(raw_val, list):
        return [str(x).strip() for x in raw_val if str(x).strip()]
    text = str(raw_val).strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except json.JSONDecodeError:
        pass
    return [x.strip() for x in text.split(",") if x.strip()]


@api_bp.route("/bootstrap", methods=["GET"])
def bootstrap():
    """取得全站初始設定與所有車輛清單。"""
    vehicles = [v.to_dict() for v in VehicleModel.all()]
    return jsonify({
        "vehicles": vehicles,
        "vehicle_types": VEHICLE_TYPES,
        "category_presets": CATEGORY_PRESETS,
        "default_spec": DEFAULT_SPEC,
    })


@api_bp.route("/vehicles", methods=["GET"])
def list_vehicles():
    return jsonify({"vehicles": [v.to_dict() for v in VehicleModel.all()]})


@api_bp.route("/vehicles", methods=["POST"])
def create_vehicle():
    payload = _json_dict()
    if payload is None:
        return jsonify({"error": "請求內容須為 JSON 物件"}), 400
    name = payload.get("name", "")
    v_type = str(payload.get("type") or "機車").strip()
    if v_type not in VEHICLE_TYPES:
        return jsonify({"error": f"不支援的車種「{v_type}」（僅限：{' / '.join(VEHICLE_TYPES)}）"}), 400
    has_gear_oil = bool(payload.get("has_gear_oil", False))
    license_plate = payload.get("license_plate", "")
    engine_number = payload.get("engine_number", "")
    manufacture_date = payload.get("manufacture_date", "")
    issue_date = payload.get("issue_date", "")
    first_reg_date = payload.get("first_reg_date", "")
    last_inspect_date = payload.get("last_inspect_date", "")
    cc = payload.get("cc", 0)

    vid, err = VehicleController.add(
        name=name,
        v_type=v_type,
        has_gear_oil=has_gear_oil,
        license_plate=license_plate,
        engine_number=engine_number,
        manufacture_date=manufacture_date,
        issue_date=issue_date,
        first_reg_date=first_reg_date,
        last_inspect_date=last_inspect_date,
        cc=cc,
    )
    if err:
        return jsonify({"error": err}), 400
    vehicle = VehicleModel.get(vid)
    return jsonify({
        "message": f"已新增車輛【{vehicle.name}】",
        "vehicle": vehicle.to_dict(),
    }), 201


@api_bp.route("/vehicles/<int:vehicle_id>", methods=["PUT"])
def update_vehicle(vehicle_id: int):
    existing_v = VehicleModel.get(vehicle_id)
    if not existing_v:
        return jsonify({"error": "找不到該車輛"}), 404
    payload = _json_dict()
    if payload is None:
        return jsonify({"error": "請求內容須為 JSON 物件"}), 400
    name = payload.get("name")
    has_gear_oil = bool(payload["has_gear_oil"]) if "has_gear_oil" in payload else existing_v.has_gear_oil
    category_list = payload.get("category_list", existing_v.category_list)
    default_spec = payload.get("default_spec", existing_v.default_spec)
    license_plate = payload.get("license_plate")
    engine_number = payload.get("engine_number")
    manufacture_date = payload.get("manufacture_date")
    issue_date = payload.get("issue_date")
    first_reg_date = payload.get("first_reg_date")
    last_inspect_date = payload.get("last_inspect_date")
    cc = payload.get("cc")
    maintenance_rules = payload.get("maintenance_rules")

    if isinstance(category_list, str):
        category_list = [x.strip() for x in category_list.splitlines() if x.strip()]

    err = VehicleController.update_settings(
        vehicle_id=vehicle_id,
        has_gear_oil=has_gear_oil,
        category_list=category_list,
        default_spec=default_spec,
        name=name,
        license_plate=license_plate,
        engine_number=engine_number,
        manufacture_date=manufacture_date,
        issue_date=issue_date,
        first_reg_date=first_reg_date,
        last_inspect_date=last_inspect_date,
        cc=cc,
        maintenance_rules=maintenance_rules,
    )
    if err:
        return jsonify({"error": err}), 400

    vehicle = VehicleModel.get(vehicle_id)
    return jsonify({
        "message": f"已更新【{vehicle.name}】的車輛設定",
        "vehicle": vehicle.to_dict(),
    })


@api_bp.route("/vehicles/<int:vehicle_id>", methods=["DELETE"])
def delete_vehicle(vehicle_id: int):
    vehicle = VehicleModel.get(vehicle_id)
    if not vehicle:
        return jsonify({"error": "找不到該車輛"}), 404
    VehicleController.delete(vehicle_id)
    return jsonify({"message": f"已刪除車輛【{vehicle.name}】及其所有紀錄與零件資料"})


@api_bp.route("/vehicles/<int:vehicle_id>/odometer", methods=["PUT"])
def update_vehicle_odometer(vehicle_id: int):
    """更新車輛「目前里程」（獨立於保養紀錄，供到期提醒計算基準）。"""
    payload = _json_dict()
    if payload is None:
        return jsonify({"error": "請求內容須為 JSON 物件"}), 400
    try:
        odometer = int(payload.get("odometer"))
    except (TypeError, ValueError):
        return jsonify({"error": "里程數格式不正確"}), 400
    if odometer < 0:
        return jsonify({"error": "里程數不能為負數"}), 400
    vehicle = VehicleModel.set_current_odometer(vehicle_id, odometer)
    if not vehicle:
        return jsonify({"error": "找不到該車輛"}), 404
    return jsonify({
        "message": f"已更新【{vehicle.name}】目前里程：{odometer:,} km",
        "vehicle": vehicle.to_dict(),
    })


@api_bp.route("/vehicles/<int:vehicle_id>/dashboard", methods=["GET"])
def vehicle_dashboard(vehicle_id: int):
    """取得單一車輛的完整保養履歷、常用原廠零件庫與累計統計。"""
    vehicle = VehicleModel.get(vehicle_id)
    if not vehicle:
        return jsonify({"error": "找不到該車輛"}), 404

    try:
        records = RecordModel.for_vehicle(vehicle_id)
        parts = PartModel.for_vehicle(vehicle_id)
        # for_vehicle 已依里程降冪排序，首筆即最大里程，免再查一次 MAX(odometer)
        last_maint_odo = records[0].odometer if records else 0
        # 目前里程 = max(最近保養紀錄里程, 車輛手動維護的目前里程)；供到期提醒計算與 AI 語境使用
        latest_odo = max(last_maint_odo, vehicle.current_odometer or 0)
        total_cost = sum(r.cost for r in records)
        due_items = compute_due_items(records, vehicle.maintenance_rules, latest_odo)
    except Exception as e:
        return jsonify({"error": f"載入儀表板失敗：{e}"}), 500

    return jsonify({
        "vehicle": vehicle.to_dict(),
        "records": [r.to_dict() for r in records],
        "parts": [p.to_dict() for p in parts],
        "stats": {
            "total_records": len(records),
            "total_cost": round(total_cost, 1),
            "latest_odometer": latest_odo,
            # 最近一次保養紀錄的里程（KPI「最近保養里程」專用；與目前里程區分）
            "last_maintenance_odometer": last_maint_odo,
            "total_parts": len(parts),
        },
        "due_items": due_items,
        # 定期檢驗（車檢）到期狀態：依道路交通安全規則第 44 條（滿 5 年起車檢，10 年以上每半年；
        # ≤250cc 機車僅 EPA 排氣檢驗每年）；初登記日留空時以發照日期為車齡基準；兩者皆空為 null（前端不顯示）
        "inspection": inspection_status(
            vehicle.first_reg_date,
            vehicle.last_inspect_date,
            vehicle.type,
            issue_date=vehicle.issue_date,
            cc=vehicle.cc,
        ),
    })


@api_bp.route("/vehicles/<int:vehicle_id>/records.csv", methods=["GET"])
def export_records_csv(vehicle_id: int):
    """匯出該車全部保養履歷為 CSV（含 BOM，Excel 直接開啟不跑版）。"""
    vehicle = VehicleModel.get(vehicle_id)
    if not vehicle:
        return jsonify({"error": "找不到該車輛"}), 404

    records = sorted(RecordModel.for_vehicle(vehicle_id), key=lambda r: (r.odometer, r.date, r.id))
    buf = io.StringIO()
    buf.write("\ufeff")  # UTF-8 BOM：讓 Excel 以 UTF-8 解讀中文
    writer = csv.writer(buf)
    writer.writerow(["日期", "里程數 (km)", "保養項目", "油品 / 零件規格", "花費 (元)", "憑證照片 (張)", "備註"])
    for r in records:
        writer.writerow([
            _csv_safe(r.date),
            r.odometer,
            _csv_safe("、".join(r.categories)),
            _csv_safe(r.oil_spec),
            r.cost,
            len(r.photo_names),
            _csv_safe(r.notes),
        ])

    display_name = f"{vehicle.name}_{datetime.now().strftime('%Y%m%d')}_保養履歷.csv"
    resp = Response(buf.getvalue(), mimetype="text/csv")
    # RFC 5987：非 ASCII 檔名用 filename* 傳 UTF-8，另附 ASCII fallback 給舊瀏覽器
    resp.headers["Content-Disposition"] = (
        f"attachment; filename=\"garage_records.csv\"; filename*=UTF-8''{quote(display_name)}"
    )
    return resp


@api_bp.route("/vehicles/<int:vehicle_id>/print", methods=["GET"])
def print_vehicle_history(vehicle_id: int):
    """開啟該車的「可列印保養履歷單」（新分頁，含列印按鈕）。"""
    vehicle = VehicleModel.get(vehicle_id)
    if not vehicle:
        return jsonify({"error": "找不到該車輛"}), 404
    records = sorted(RecordModel.for_vehicle(vehicle_id), key=lambda r: (r.odometer, r.date, r.id))
    total_cost = sum(r.cost for r in records)
    return render_template(
        "print_record.html",
        vehicle=vehicle,
        records=records,
        total_cost=total_cost,
        latest_odo=max(RecordModel.latest_odometer(vehicle_id) or 0, vehicle.current_odometer or 0),
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )


# =============================================================================
# 一鍵備份（SQLite online backup + 全部媒體照片 → 時間戳 zip，保留最近 10 份）
# =============================================================================
@api_bp.route("/backup", methods=["POST"])
def create_backup_route():
    try:
        info = BackupController.create_backup()
    except Exception as e:
        return jsonify({"error": f"備份失敗：{e}"}), 500
    BackupController.prune_old_backups()
    return jsonify({"message": f"備份完成：{info['filename']}", "backup": info})


@api_bp.route("/backup", methods=["GET"])
def list_backups_route():
    return jsonify({"backups": BackupController.list_backups()})


@api_bp.route("/backup/<path:filename>", methods=["GET"])
def download_backup(filename: str):
    path = BackupController.download_path(filename)
    if not path:
        return jsonify({"error": "找不到該備份檔（可能已被自動清理）"}), 404
    return send_file(path, as_attachment=True, download_name=os.path.basename(path), mimetype="application/zip")


# =============================================================================
# 零件庫存快調（支援直接設值 stock_qty 或離線佇列增減量 delta + client_uuid 去重）
# =============================================================================
@api_bp.route("/parts/<int:part_id>/stock", methods=["PUT"])
def update_part_stock(part_id: int):
    payload = _json_dict()
    if payload is None:
        return jsonify({"error": "請求內容須為 JSON 物件"}), 400
    if "delta" in payload and payload.get("delta") is not None:
        try:
            delta = int(payload.get("delta"))
        except (TypeError, ValueError):
            return jsonify({"error": "庫存增減量格式不正確"}), 400
        client_uuid = str(payload.get("client_uuid") or "").strip()
        part = PartModel.adjust_stock(part_id, delta, client_uuid=client_uuid)
        if not part:
            return jsonify({"error": "找不到該筆零件資料"}), 404
        return jsonify({"message": f"已更新【{part.name}】庫存：{part.stock_qty} 件", "part": part.to_dict()})

    try:
        qty = int(payload.get("stock_qty"))
    except (TypeError, ValueError):
        return jsonify({"error": "庫存數量格式不正確"}), 400
    if qty < 0:
        return jsonify({"error": "庫存數量不能為負數"}), 400
    part = PartModel.set_stock(part_id, qty)
    if not part:
        return jsonify({"error": "找不到該筆零件資料"}), 404
    return jsonify({"message": f"已更新【{part.name}】庫存：{qty} 件", "part": part.to_dict()})


@api_bp.route("/vehicles/<int:vehicle_id>/records", methods=["POST"])
def create_record(vehicle_id: int):
    vehicle = VehicleModel.get(vehicle_id)
    if not vehicle:
        return jsonify({"error": "找不到該車輛"}), 404

    form = request.form
    photos = request.files.getlist("photos")

    try:
        data = {
            "date": form.get("date", ""),
            "odometer": int(form.get("odometer") or 0),
            # 單次保養多項目：categories 為 JSON 陣列 / 分隔字串；空值時退回舊版 category
            "categories": _parse_categories(form.get("categories"), form.get("category")),
            "oil_spec": form.get("oil_spec", ""),
            "cost": float(form.get("cost") or 0),
            "notes": form.get("notes", ""),
            "client_uuid": form.get("client_uuid", ""),
        }
        rec = RecordController.save(vehicle_id=vehicle_id, data=data, photos=photos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"儲存失敗：{e}"}), 500

    return jsonify({
        "message": f"{vehicle.name} 的 {rec.odometer:,} km 保養紀錄已儲存",
        "record": rec.to_dict(),
    }), 201


@api_bp.route("/records/<int:record_id>", methods=["PUT"])
def update_record(record_id: int):
    existing = RecordModel.get(record_id)
    if not existing:
        return jsonify({"error": "找不到該筆保養紀錄"}), 404

    form = request.form
    photos = request.files.getlist("photos")
    keep_photos = _parse_keep_photos(form.get("keep_photos"))

    try:
        vehicle_id = int(form.get("vehicle_id") or existing.vehicle_id)
        if not VehicleModel.get(vehicle_id):
            return jsonify({"error": "找不到目標車輛"}), 404

        cats = _parse_categories(form.get("categories"), form.get("category"), fallback=existing.categories)
        raw_odo = form.get("odometer")
        raw_cost = form.get("cost")
        data = {
            "date": form.get("date", existing.date),
            "odometer": int(raw_odo) if (raw_odo is not None and str(raw_odo).strip() != "") else existing.odometer,
            "categories": cats,
            "oil_spec": form.get("oil_spec", existing.oil_spec),
            "cost": float(raw_cost) if (raw_cost is not None and str(raw_cost).strip() != "") else existing.cost,
            "notes": form.get("notes", existing.notes),
        }
        rec = RecordController.save(
            vehicle_id=vehicle_id,
            data=data,
            photos=photos,
            edit_id=record_id,
            keep_photos=keep_photos,
        )
    except LookupError as e:
        return jsonify({"error": str(e)}), 404
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"更新失敗：{e}"}), 500

    return jsonify({
        "message": f"已更新 {rec.date}（{rec.odometer:,} km）的保養紀錄",
        "record": rec.to_dict(),
    })


@api_bp.route("/records/<int:record_id>", methods=["DELETE"])
def delete_record(record_id: int):
    existing = RecordModel.get(record_id)
    if not existing:
        return jsonify({"error": "找不到該筆保養紀錄"}), 404
    label = existing.label
    RecordController.delete(record_id)
    return jsonify({"message": f"已刪除紀錄：{label}"})


@api_bp.route("/vehicles/<int:vehicle_id>/parts", methods=["POST"])
def create_part(vehicle_id: int):
    vehicle = VehicleModel.get(vehicle_id)
    if not vehicle:
        return jsonify({"error": "找不到該車輛"}), 404

    form = request.form
    photos = request.files.getlist("photos")
    data = {
        "name": form.get("name", ""),
        "part_number": form.get("part_number", ""),
        "category": form.get("category", ""),
        "spec": form.get("spec", ""),
        "reference_price": form.get("reference_price") or 0,
        "notes": form.get("notes", ""),
        "stock_qty": form.get("stock_qty") or 0,
        "reorder_point": form.get("reorder_point") or 0,
        "client_uuid": form.get("client_uuid", ""),
    }
    try:
        part, err = PartController.save(vehicle_id=vehicle_id, data=data, photos=photos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"儲存失敗：{e}"}), 500
    if err:
        return jsonify({"error": err}), 400

    return jsonify({
        "message": f"已新增常用零件【{part.name}】",
        "part": part.to_dict(),
    }), 201


@api_bp.route("/parts/<int:part_id>", methods=["PUT"])
def update_part(part_id: int):
    existing = PartModel.get(part_id)
    if not existing:
        return jsonify({"error": "找不到該筆零件資料"}), 404

    form = request.form
    photos = request.files.getlist("photos")
    keep_photos = _parse_keep_photos(form.get("keep_photos"))

    try:
        vehicle_id = int(form.get("vehicle_id") or existing.vehicle_id)
        if not VehicleModel.get(vehicle_id):
            return jsonify({"error": "找不到目標車輛"}), 404

        data = {
            "name": form.get("name", existing.name),
            "part_number": form.get("part_number", existing.part_number),
            "category": form.get("category", existing.category),
            "spec": form.get("spec", existing.spec),
            "reference_price": form.get("reference_price") if form.get("reference_price") is not None else existing.reference_price,
            "notes": form.get("notes", existing.notes),
            "stock_qty": form.get("stock_qty") if form.get("stock_qty") is not None else existing.stock_qty,
            "reorder_point": form.get("reorder_point") if form.get("reorder_point") is not None else existing.reorder_point,
        }
        part, err = PartController.save(
            vehicle_id=vehicle_id,
            data=data,
            photos=photos,
            edit_id=part_id,
            keep_photos=keep_photos,
        )
    except LookupError as e:
        return jsonify({"error": str(e)}), 404
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"更新失敗：{e}"}), 500
    if err:
        return jsonify({"error": err}), 400

    return jsonify({
        "message": f"已更新零件【{part.name}】",
        "part": part.to_dict(),
    })


@api_bp.route("/parts/<int:part_id>", methods=["DELETE"])
def delete_part(part_id: int):
    existing = PartModel.get(part_id)
    if not existing:
        return jsonify({"error": "找不到該筆零件資料"}), 404
    name = existing.name
    PartController.delete(part_id)
    return jsonify({"message": f"已刪除零件【{name}】"})


# =============================================================================
# AI 汽機車維修助手 API (SDK 模式: google-antigravity Python SDK)
# =============================================================================

@api_bp.route("/ai/config", methods=["GET"])
def get_ai_config():
    """取得 AI 維修助手的引擎狀態與設定。"""
    return jsonify(AiController.get_config_status())


@api_bp.route("/ai/config", methods=["PUT"])
def update_ai_config():
    """更新 AI 維修助手的 API Key、引擎模式 (sdk/cli) 與模型名稱。"""
    payload = request.get_json(silent=True) or {}
    status = AiController.update_config(
        api_key=payload.get("api_key"),
        engine_mode=payload.get("engine_mode"),
        model=payload.get("model"),
    )
    return jsonify({
        "message": "已儲存 AI 維修助手引擎設定",
        "config": status,
    })


@api_bp.route("/vehicles/<int:vehicle_id>/ai/sessions", methods=["GET"])
def list_ai_sessions(vehicle_id: int):
    """取得指定車輛的所有 AI 對話串清單。"""
    vehicle = VehicleModel.get(vehicle_id)
    if not vehicle:
        return jsonify({"error": "找不到該車輛"}), 404
    sessions = AiController.list_sessions(vehicle_id)
    return jsonify({"sessions": sessions})


@api_bp.route("/vehicles/<int:vehicle_id>/ai/sessions", methods=["POST"])
def create_ai_session(vehicle_id: int):
    """為指定車輛建立一個新的 AI 對話串。"""
    vehicle = VehicleModel.get(vehicle_id)
    if not vehicle:
        return jsonify({"error": "找不到該車輛"}), 404
    payload = request.get_json(silent=True) or {}
    title = payload.get("title") or "新對話"
    session = AiController.create_session(vehicle_id, title=title)
    return jsonify({"session": session}), 201


@api_bp.route("/ai/sessions/<int:session_id>", methods=["GET"])
def get_ai_session_detail(session_id: int):
    """取得單一對話串的完整歷史訊息。"""
    detail = AiController.get_session_detail(session_id)
    if not detail:
        return jsonify({"error": "找不到該筆對話紀錄"}), 404
    return jsonify({"session": detail})


@api_bp.route("/ai/sessions/<int:session_id>", methods=["DELETE"])
def delete_ai_session(session_id: int):
    """刪除單一 AI 對話串及其訊息。"""
    ok = AiController.delete_session(session_id)
    if not ok:
        return jsonify({"error": "找不到該筆對話紀錄"}), 404
    return jsonify({"message": "已刪除該筆 AI 對話紀錄"})


def _parse_ai_chat_request():
    """同時支援 multipart/form-data（含圖片/文件上傳）與 application/json 請求。"""
    if request.content_type and "multipart/form-data" in request.content_type.lower():
        form = request.form
        message = form.get("message", "")
        vehicle_id = form.get("vehicle_id")
        conversation_id = form.get("conversation_id") or None
        session_id = form.get("session_id")
        files = request.files.getlist("attachments")
    else:
        payload = request.get_json(silent=True) or {}
        message = payload.get("message", "")
        vehicle_id = payload.get("vehicle_id")
        conversation_id = payload.get("conversation_id") or None
        session_id = payload.get("session_id")
        files = []

    vid = int(vehicle_id) if vehicle_id is not None and str(vehicle_id).strip() not in ("", "null", "undefined") else None
    sid = int(session_id) if session_id is not None and str(session_id).strip() not in ("", "null", "undefined") else None
    attachments = AiController.save_uploaded_attachments(files) if files else []
    return message, vid, conversation_id, sid, attachments


@api_bp.route("/ai/chat", methods=["POST"])
def ai_chat():
    """執行 AI 汽機車維修助手對話（支援文字 + 圖片/文件多模態辨識與 Function Calling）。"""
    try:
        message, vid, conversation_id, sid, attachments = _parse_ai_chat_request()
        result = AiController.chat(
            message=message,
            vehicle_id=vid,
            conversation_id=conversation_id,
            session_id=sid,
            attachments=attachments,
        )
        return jsonify(result)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@api_bp.route("/ai/chat/async", methods=["POST"])
def ai_chat_async():
    """非同步啟動 AI 診斷背景任務（支援文字 + 圖片/文件上傳），立即回傳 job_id 與 session_id。"""
    try:
        message, vid, conversation_id, sid, attachments = _parse_ai_chat_request()
        job_info = AiController.start_async_chat(
            message=message,
            vehicle_id=vid,
            conversation_id=conversation_id,
            session_id=sid,
            attachments=attachments,
        )
        return jsonify(job_info), 202
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@api_bp.route("/ai/chat/job/<string:job_id>", methods=["GET"])
def ai_chat_job_status(job_id: str):
    """輪詢非同步 AI 診斷任務進度與結果。"""
    job = AiController.get_job_status(job_id)
    if not job:
        return jsonify({"error": "找不到該筆 AI 診斷任務或已過期"}), 404
    return jsonify(job)



