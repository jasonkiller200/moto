"""RESTful JSON API 路由（Flask Views 層，負責解析請求並呼叫 Controllers / Models）。"""
import json
from flask import Blueprint, jsonify, request

from config import CATEGORY_PRESETS, DEFAULT_SPEC, VEHICLE_TYPES
from ..controllers import AiController, PartController, RecordController, VehicleController
from ..models import PartModel, RecordModel, VehicleModel

api_bp = Blueprint("api", __name__, url_prefix="/api")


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
    payload = request.get_json(silent=True) or {}
    name = payload.get("name", "")
    v_type = payload.get("type", "機車")
    has_gear_oil = bool(payload.get("has_gear_oil", False))
    license_plate = payload.get("license_plate", "")
    engine_number = payload.get("engine_number", "")
    manufacture_date = payload.get("manufacture_date", "")
    issue_date = payload.get("issue_date", "")

    vid, err = VehicleController.add(
        name=name,
        v_type=v_type,
        has_gear_oil=has_gear_oil,
        license_plate=license_plate,
        engine_number=engine_number,
        manufacture_date=manufacture_date,
        issue_date=issue_date,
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
    payload = request.get_json(silent=True) or {}
    name = payload.get("name")
    has_gear_oil = bool(payload.get("has_gear_oil", False))
    category_list = payload.get("category_list", [])
    default_spec = payload.get("default_spec", "")
    license_plate = payload.get("license_plate")
    engine_number = payload.get("engine_number")
    manufacture_date = payload.get("manufacture_date")
    issue_date = payload.get("issue_date")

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


@api_bp.route("/vehicles/<int:vehicle_id>/dashboard", methods=["GET"])
def vehicle_dashboard(vehicle_id: int):
    """取得單一車輛的完整保養履歷、常用原廠零件庫與累計統計。"""
    vehicle = VehicleModel.get(vehicle_id)
    if not vehicle:
        return jsonify({"error": "找不到該車輛"}), 404

    records = RecordModel.for_vehicle(vehicle_id)
    parts = PartModel.for_vehicle(vehicle_id)
    latest_odo = RecordModel.latest_odometer(vehicle_id) or 0
    total_cost = sum(r.cost for r in records)

    return jsonify({
        "vehicle": vehicle.to_dict(),
        "records": [r.to_dict() for r in records],
        "parts": [p.to_dict() for p in parts],
        "stats": {
            "total_records": len(records),
            "total_cost": round(total_cost, 1),
            "latest_odometer": latest_odo,
            "total_parts": len(parts),
        },
    })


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
            "category": form.get("category", ""),
            "oil_spec": form.get("oil_spec", ""),
            "cost": float(form.get("cost") or 0),
            "notes": form.get("notes", ""),
        }
        rec = RecordController.save(vehicle_id=vehicle_id, data=data, photos=photos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"儲存失敗：{e}"}), 500

    return jsonify({
        "message": f"🎉 {vehicle.name} 的 {rec.odometer:,} km 保養紀錄已儲存！",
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
    vehicle_id = int(form.get("vehicle_id") or existing.vehicle_id)

    try:
        data = {
            "date": form.get("date", existing.date),
            "odometer": int(form.get("odometer") if form.get("odometer") is not None else existing.odometer),
            "category": form.get("category", existing.category),
            "oil_spec": form.get("oil_spec", existing.oil_spec),
            "cost": float(form.get("cost") if form.get("cost") is not None else existing.cost),
            "notes": form.get("notes", existing.notes),
        }
        rec = RecordController.save(
            vehicle_id=vehicle_id,
            data=data,
            photos=photos,
            edit_id=record_id,
            keep_photos=keep_photos,
        )
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"更新失敗：{e}"}), 500

    return jsonify({
        "message": f"💾 已更新 {rec.date}（{rec.odometer:,} km）的保養紀錄！",
        "record": rec.to_dict(),
    })


@api_bp.route("/records/<int:record_id>", methods=["DELETE"])
def delete_record(record_id: int):
    existing = RecordModel.get(record_id)
    if not existing:
        return jsonify({"error": "找不到該筆保養紀錄"}), 404
    label = existing.label
    RecordController.delete(record_id)
    return jsonify({"message": f"🗑 已刪除紀錄：{label}"})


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
    }
    part, err = PartController.save(vehicle_id=vehicle_id, data=data, photos=photos)
    if err:
        return jsonify({"error": err}), 400

    return jsonify({
        "message": f"🔩 已新增常用零件【{part.name}】",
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
    vehicle_id = int(form.get("vehicle_id") or existing.vehicle_id)

    data = {
        "name": form.get("name", existing.name),
        "part_number": form.get("part_number", existing.part_number),
        "category": form.get("category", existing.category),
        "spec": form.get("spec", existing.spec),
        "reference_price": form.get("reference_price") if form.get("reference_price") is not None else existing.reference_price,
        "notes": form.get("notes", existing.notes),
    }
    part, err = PartController.save(
        vehicle_id=vehicle_id,
        data=data,
        photos=photos,
        edit_id=part_id,
        keep_photos=keep_photos,
    )
    if err:
        return jsonify({"error": err}), 400

    return jsonify({
        "message": f"💾 已更新零件【{part.name}】",
        "part": part.to_dict(),
    })


@api_bp.route("/parts/<int:part_id>", methods=["DELETE"])
def delete_part(part_id: int):
    existing = PartModel.get(part_id)
    if not existing:
        return jsonify({"error": "找不到該筆零件資料"}), 404
    name = existing.name
    PartController.delete(part_id)
    return jsonify({"message": f"🗑 已刪除零件【{name}】"})


# =============================================================================
# AI 汽機車維修助手 API (方案 B: google-antigravity SDK)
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
        "message": "✅ 已儲存 AI 維修助手引擎設定",
        "config": status,
    })


@api_bp.route("/ai/chat", methods=["POST"])
def ai_chat():
    """執行 AI 汽機車維修助手對話（自動帶入指定車輛上下文並支援 Function Calling）。"""
    payload = request.get_json(silent=True) or {}
    message = payload.get("message", "")
    vehicle_id = payload.get("vehicle_id")
    conversation_id = payload.get("conversation_id")

    try:
        vid = int(vehicle_id) if vehicle_id is not None and str(vehicle_id).strip() != "" else None
        result = AiController.chat(
            message=message,
            vehicle_id=vid,
            conversation_id=conversation_id,
        )
        return jsonify(result)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@api_bp.route("/ai/chat/async", methods=["POST"])
def ai_chat_async():
    """非同步啟動 AI 診斷背景任務，立即回傳 job_id（避免區網手機瀏覽器因長連線逾時中斷）。"""
    payload = request.get_json(silent=True) or {}
    message = payload.get("message", "")
    vehicle_id = payload.get("vehicle_id")
    conversation_id = payload.get("conversation_id")

    try:
        vid = int(vehicle_id) if vehicle_id is not None and str(vehicle_id).strip() != "" else None
        job_id = AiController.start_async_chat(
            message=message,
            vehicle_id=vid,
            conversation_id=conversation_id,
        )
        return jsonify({"job_id": job_id, "status": "running"}), 202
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



