"""AI 汽機車維修助手 Controller（SDK 模式：整合官方 google-antigravity Python SDK + 資料庫工具呼叫 + 多模態圖片/文件辨識 + 多對話紀錄持久化）。"""
from __future__ import annotations

import asyncio
import datetime
import importlib.metadata
import json
import logging
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from config import BASE_DIR, MEDIA_DIR
from ..models import PartModel, RecordModel, VehicleModel, db, get_setting, set_setting

logger = logging.getLogger("moto_garage.ai")

AI_SESSIONS_DIR = os.path.join(BASE_DIR, ".ai_sessions")
EMPTY_CLI_WS_DIR = os.path.join(AI_SESSIONS_DIR, "empty_ws")
DEFAULT_AGY_MODEL = "gemini-3.8-flash"
AGY_CLI_DEFAULT_PATH = os.path.expanduser(r"~\.gemini\bin\agy.exe")

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
ALLOWED_DOC_EXTS = {".pdf", ".txt", ".csv", ".json", ".md", ".html", ".xml", ".rtf"}
TEXT_INLINE_EXTS = {".txt", ".csv", ".json", ".md", ".html", ".xml"}

EXT_TO_CANONICAL_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/plain",
    ".csv": "text/csv",
    ".json": "application/json",
    ".html": "text/html",
    ".xml": "text/xml",
    ".rtf": "text/rtf",
}

# 確保在 Windows 下所有透過 subprocess.Popen 啟動的子程序（含 SDK 內部的 localharness.exe 與 agy.exe）
# 皆預設附帶 CREATE_NO_WINDOW，徹底消除背景服務下彈出黑色視窗的問題。
if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
    _orig_popen_init = subprocess.Popen.__init__
    if not getattr(subprocess.Popen.__init__, "_no_window_patched", False):
        def _silent_popen_init(self, *args, **kwargs):
            kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
            _orig_popen_init(self, *args, **kwargs)

        _silent_popen_init._no_window_patched = True  # type: ignore[attr-defined]
        subprocess.Popen.__init__ = _silent_popen_init  # type: ignore[method-assign]

# 非同步背景任務佇列（解決手機區網瀏覽器因長連線逾時或螢幕休眠導致 fetch 中斷的問題）
_JOBS_LOCK = threading.Lock()
_CHAT_JOBS: dict[str, dict[str, Any]] = {}
_AI_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ai-chat")

# SDK 單輪對話逾時（秒）：harness/WebSocket 卡死時取消並回收子程序，避免永久洩漏
SDK_CHAT_TIMEOUT_SECONDS = 180


def _now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _safe_filename_part(name: str) -> str:
    cleaned = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "_", (name or "file").strip())
    return cleaned[:60] or "file"


def _derive_session_title(message: str, attachments: list[dict[str, Any]] | None = None) -> str:
    """從使用者第一句提問或上傳檔案自動產生簡潔的對話標題。"""
    text = (message or "").strip()
    if "保養健檢報告" in text:
        return "保養健檢與下次建議"
    if "異常症狀排查" in text:
        return "異常症狀與通病排查"
    if "常用原廠零件庫" in text and "日常保養常見耗材" in text:
        return "耗材規格與原廠料號"
    if "歷史保養花費結構" in text:
        return "歷史花費與養車分析"
    if attachments and ("請幫我仔細辨識並分析" in text or not text):
        first_att = attachments[0].get("original_name") or "檔案"
        return f"AI 辨識：{first_att[:16]}"
    first_line = text.splitlines()[0].strip() if text else "新對話"
    if len(first_line) > 22:
        return first_line[:22] + "…"
    return first_line or "新對話"


# =============================================================================
# Custom Python Tools for google-antigravity Agent (SDK 模式 Function Calling)
# =============================================================================

def get_fleet_vehicles() -> str:
    """查詢車庫內所有車輛的完整清單與基本資料（包含車輛 ID、名稱、車種、車牌號碼、引擎號碼、出廠年月、發照日期、最新里程與預設規格）。"""
    vehicles = VehicleModel.all()
    result = []
    for v in vehicles:
        records = RecordModel.for_vehicle(v.id)
        parts = PartModel.for_vehicle(v.id)
        latest_odo = max(RecordModel.latest_odometer(v.id) or 0, v.current_odometer or 0)
        total_cost = round(sum(r.cost for r in records), 1)
        result.append({
            "vehicle_id": v.id,
            "name": v.name,
            "type": v.type,
            "has_gear_oil": v.has_gear_oil,
            "license_plate": v.license_plate,
            "engine_number": v.engine_number,
            "manufacture_date": v.manufacture_date,
            "issue_date": v.issue_date,
            "default_spec": v.default_spec,
            "latest_odometer_km": latest_odo,
            "total_records_count": len(records),
            "total_maintenance_cost_twd": total_cost,
            "total_oem_parts_count": len(parts),
        })
    return json.dumps({"vehicles": result}, ensure_ascii=False)


def get_vehicle_maintenance_records(vehicle_id: int, limit: int = 30) -> str:
    """查詢指定車輛 (vehicle_id) 的歷史保養紀錄明細與各保養項目距今里程統計。

    Args:
        vehicle_id: 車輛 ID（整數）。
        limit: 最多回傳幾筆最新保養紀錄（預設 30 筆）。
    """
    vehicle = VehicleModel.get(int(vehicle_id))
    if not vehicle:
        return json.dumps({"error": f"找不到 vehicle_id={vehicle_id} 的車輛"}, ensure_ascii=False)

    records = RecordModel.for_vehicle(vehicle.id)
    latest_odo = max(RecordModel.latest_odometer(vehicle.id) or 0, vehicle.current_odometer or 0)

    # 計算各保養分類最後一次施工的里程與日期（多項目紀錄會同時更新其涵蓋的每一個項目）
    last_by_category: dict[str, dict[str, Any]] = {}
    for r in records:  # records 已依 odometer DESC, date DESC 排序
        for raw_cat in (r.categories or ["未分類"]):
            cat = (raw_cat or "未分類").strip() or "未分類"
            if cat not in last_by_category:
                last_by_category[cat] = {
                    "last_date": r.date,
                    "last_odometer_km": r.odometer,
                    "km_since_last_service": max(0, latest_odo - r.odometer),
                    "last_spec": r.oil_spec,
                    "last_cost": r.cost,
                    "last_notes": r.notes,
                }

    sliced = records[: max(1, int(limit or 30))]
    return json.dumps({
        "vehicle": vehicle.to_dict(),
        "latest_odometer_km": latest_odo,
        "total_records": len(records),
        "total_cost_twd": round(sum(r.cost for r in records), 1),
        "last_service_by_category": last_by_category,
        "recent_records": [
            {
                "id": r.id,
                "date": r.date,
                "odometer_km": r.odometer,
                "category": r.category,
                "categories": r.categories,
                "oil_or_part_spec": r.oil_spec,
                "cost_twd": r.cost,
                "notes": r.notes,
            }
            for r in sliced
        ],
    }, ensure_ascii=False)


def get_vehicle_oem_parts(vehicle_id: int) -> str:
    """查詢指定車輛 (vehicle_id) 已建檔的「常用原廠零件庫」清單（含零件名稱、原廠料號 Part No.、規格、參考單價與備註）。

    Args:
        vehicle_id: 車輛 ID（整數）。
    """
    vehicle = VehicleModel.get(int(vehicle_id))
    if not vehicle:
        return json.dumps({"error": f"找不到 vehicle_id={vehicle_id} 的車輛"}, ensure_ascii=False)

    parts = PartModel.for_vehicle(vehicle.id)
    return json.dumps({
        "vehicle_id": vehicle.id,
        "vehicle_name": vehicle.name,
        "parts_count": len(parts),
        "oem_parts": [
            {
                "id": p.id,
                "name": p.name,
                "part_number": p.part_number,
                "category": p.category,
                "spec": p.spec,
                "reference_price_twd": p.reference_price,
                "notes": p.notes,
            }
            for p in parts
        ],
    }, ensure_ascii=False)


def search_garage_history(keyword: str) -> str:
    """跨全車隊搜尋保養紀錄與常用原廠零件庫中的關鍵字（例如搜尋「機油」、「火星塞」、「電瓶」、「5W-30」或料號）。

    Args:
        keyword: 要搜尋的關鍵字字串。
    """
    kw = (keyword or "").strip().lower()
    if not kw:
        return json.dumps({"error": "請提供搜尋關鍵字"}, ensure_ascii=False)

    matched_records = []
    matched_parts = []
    for v in VehicleModel.all():
        for r in RecordModel.for_vehicle(v.id):
            haystack = f"{' '.join(r.categories)} {r.oil_spec} {r.notes} {r.date}".lower()
            if kw in haystack:
                matched_records.append({
                    "vehicle_id": v.id,
                    "vehicle_name": v.name,
                    "date": r.date,
                    "odometer_km": r.odometer,
                    "category": r.category,
                    "categories": r.categories,
                    "spec": r.oil_spec,
                    "cost_twd": r.cost,
                    "notes": r.notes,
                })
        for p in PartModel.for_vehicle(v.id):
            haystack = f"{p.name} {p.part_number} {p.category} {p.spec} {p.notes}".lower()
            if kw in haystack:
                matched_parts.append({
                    "vehicle_id": v.id,
                    "vehicle_name": v.name,
                    "name": p.name,
                    "part_number": p.part_number,
                    "category": p.category,
                    "spec": p.spec,
                    "reference_price_twd": p.reference_price,
                    "notes": p.notes,
                })

    return json.dumps({
        "keyword": keyword,
        "matched_records": matched_records[:30],
        "matched_parts": matched_parts[:30],
    }, ensure_ascii=False)


GARAGE_TOOLS = [
    get_fleet_vehicles,
    get_vehicle_maintenance_records,
    get_vehicle_oem_parts,
    search_garage_history,
]

TOOL_DISPLAY_NAMES = {
    "get_fleet_vehicles": "查詢全車隊車輛清單",
    "get_vehicle_maintenance_records": "調閱車輛保養履歷明細",
    "get_vehicle_oem_parts": "查詢常用原廠零件庫",
    "search_garage_history": "搜尋車庫歷史紀錄與料號",
    "search_web": "搜尋網路技術資料",
    "read_url_content": "讀取網頁技術規格",
    "view_file": "AI 視覺/文件辨識",
}


class AiController:
    """整合 google-antigravity SDK (SDK 模式) 與車庫 SQLite 資料庫的 AI 維修助手控制器。"""

    # =========================================================================
    # 附件上傳處理 (支援圖片 JPG/PNG/WebP/BMP 與文件 PDF/TXT/CSV/JSON/MD)
    # =========================================================================

    @staticmethod
    def save_uploaded_attachments(file_storages: list[Any] | None) -> list[dict[str, Any]]:
        """將前端上傳的圖片或文件儲存至 MEDIA_DIR 並回傳描述清單。"""
        if not file_storages:
            return []

        os.makedirs(MEDIA_DIR, exist_ok=True)
        saved_items: list[dict[str, Any]] = []
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

        for fs in file_storages:
            if not fs or not getattr(fs, "filename", ""):
                continue
            orig_name = os.path.basename(fs.filename)
            ext = os.path.splitext(orig_name)[1].lower()
            if ext not in ALLOWED_IMAGE_EXTS and ext not in ALLOWED_DOC_EXTS:
                raise ValueError(
                    f"不支援的檔案格式「{orig_name}」。支援圖片 (JPG/PNG/WebP/BMP) 與文件 (PDF/TXT/CSV/JSON/MD)。"
                )

            uid = uuid.uuid4().hex[:6]
            safe_base = _safe_filename_part(os.path.splitext(orig_name)[0])
            saved_name = f"ai_chat_{ts}_{uid}_{safe_base}{ext}"
            abs_path = os.path.join(MEDIA_DIR, saved_name)
            fs.save(abs_path)

            is_image = ext in ALLOWED_IMAGE_EXTS
            guessed_mime = EXT_TO_CANONICAL_MIME.get(ext)
            if not guessed_mime:
                guessed_mime, _ = mimetypes.guess_type(abs_path)
            if not guessed_mime:
                guessed_mime = "image/jpeg" if is_image else "text/plain"

            saved_items.append({
                "filename": saved_name,
                "original_name": orig_name,
                "mime_type": guessed_mime,
                "is_image": is_image,
                "url": f"/media/{saved_name}",
                "abs_path": abs_path,
            })

        return saved_items

    # =========================================================================
    # 對話紀錄 (Sessions & Messages) SQLite 持久化管理
    # =========================================================================

    @staticmethod
    def list_sessions(vehicle_id: int) -> list[dict[str, Any]]:
        """取得指定車輛的所有 AI 對話串清單（依最後更新時間倒序排列）。"""
        with db() as conn:
            rows = conn.execute(
                """
                SELECT s.id, s.vehicle_id, s.title, s.sdk_conversation_id, s.created_at, s.updated_at,
                       COUNT(m.id) AS message_count
                FROM ai_sessions s
                LEFT JOIN ai_messages m ON m.session_id = s.id
                WHERE s.vehicle_id = ?
                GROUP BY s.id
                ORDER BY s.updated_at DESC, s.id DESC
                """,
                (int(vehicle_id),),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "vehicle_id": r["vehicle_id"],
                "title": r["title"],
                "sdk_conversation_id": r["sdk_conversation_id"] or "",
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "message_count": r["message_count"],
            }
            for r in rows
        ]

    @staticmethod
    def get_session_detail(session_id: int) -> dict[str, Any] | None:
        """取得單一對話串的完整設定與所有歷史訊息（含附件清單）。"""
        with db() as conn:
            s_row = conn.execute(
                "SELECT id, vehicle_id, title, sdk_conversation_id, created_at, updated_at FROM ai_sessions WHERE id = ?",
                (int(session_id),),
            ).fetchone()
            if not s_row:
                return None

            m_rows = conn.execute(
                "SELECT id, role, content, tool_calls, attachments, engine_label, created_at FROM ai_messages WHERE session_id = ? ORDER BY id ASC",
                (int(session_id),),
            ).fetchall()

        messages = []
        for m in m_rows:
            try:
                tools = json.loads(m["tool_calls"] or "[]")
                if not isinstance(tools, list):
                    tools = []
            except Exception:
                tools = []

            try:
                atts = json.loads(m["attachments"] or "[]")
                if not isinstance(atts, list):
                    atts = []
            except Exception:
                atts = []

            messages.append({
                "id": m["id"],
                "role": m["role"],
                "content": m["content"],
                "tool_calls": tools,
                "attachments": atts,
                "engine_label": m["engine_label"] or "",
                "created_at": m["created_at"],
            })

        return {
            "id": s_row["id"],
            "vehicle_id": s_row["vehicle_id"],
            "title": s_row["title"],
            "sdk_conversation_id": s_row["sdk_conversation_id"] or "",
            "created_at": s_row["created_at"],
            "updated_at": s_row["updated_at"],
            "messages": messages,
        }

    @staticmethod
    def create_session(vehicle_id: int, title: str = "新對話") -> dict[str, Any]:
        """為指定車輛建立一個新的 AI 對話串。"""
        now = _now_str()
        clean_title = (title or "新對話").strip() or "新對話"
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO ai_sessions (vehicle_id, title, sdk_conversation_id, created_at, updated_at) VALUES (?, ?, '', ?, ?)",
                (int(vehicle_id), clean_title, now, now),
            )
            sid = cur.lastrowid
        return {
            "id": sid,
            "vehicle_id": int(vehicle_id),
            "title": clean_title,
            "sdk_conversation_id": "",
            "created_at": now,
            "updated_at": now,
            "message_count": 0,
            "messages": [],
        }

    @staticmethod
    def delete_session(session_id: int) -> bool:
        """刪除指定的 AI 對話串及其所有訊息與上傳附件檔案。"""
        files_to_remove: list[str] = []
        with db() as conn:
            exists = conn.execute("SELECT id FROM ai_sessions WHERE id = ?", (int(session_id),)).fetchone()
            if not exists:
                return False
            att_rows = conn.execute(
                "SELECT attachments FROM ai_messages WHERE session_id = ?",
                (int(session_id),),
            ).fetchall()
            for r in att_rows:
                try:
                    items = json.loads(r["attachments"] or "[]")
                    for it in items:
                        fname = it.get("filename")
                        if fname:
                            files_to_remove.append(fname)
                except Exception:
                    pass
            conn.execute("DELETE FROM ai_jobs WHERE session_id = ?", (int(session_id),))
            conn.execute("DELETE FROM ai_messages WHERE session_id = ?", (int(session_id),))
            conn.execute("DELETE FROM ai_sessions WHERE id = ?", (int(session_id),))

        for fname in files_to_remove:
            safe_name = os.path.basename(str(fname))
            if not safe_name:
                continue
            fpath = os.path.join(MEDIA_DIR, safe_name)
            if os.path.isfile(fpath):
                try:
                    os.remove(fpath)
                except OSError:
                    pass
        return True

    @staticmethod
    def _append_message(
        session_id: int,
        role: str,
        content: str,
        tool_calls: list[str] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        engine_label: str = "",
        sdk_conversation_id: str | None = None,
    ) -> int:
        now = _now_str()
        tools_json = json.dumps(tool_calls or [], ensure_ascii=False)
        # 儲存至 DB 的附件不需保留伺服器絕對路徑 abs_path
        public_atts = [
            {
                "filename": a.get("filename", ""),
                "original_name": a.get("original_name", ""),
                "mime_type": a.get("mime_type", ""),
                "is_image": bool(a.get("is_image", False)),
                "url": a.get("url", ""),
            }
            for a in (attachments or [])
        ]
        atts_json = json.dumps(public_atts, ensure_ascii=False)

        with db() as conn:
            cur = conn.execute(
                "INSERT INTO ai_messages (session_id, role, content, tool_calls, attachments, engine_label, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (int(session_id), role, content, tools_json, atts_json, engine_label or "", now),
            )
            if sdk_conversation_id:
                conn.execute(
                    "UPDATE ai_sessions SET updated_at = ?, sdk_conversation_id = ? WHERE id = ?",
                    (now, sdk_conversation_id, int(session_id)),
                )
            else:
                conn.execute(
                    "UPDATE ai_sessions SET updated_at = ? WHERE id = ?",
                    (now, int(session_id)),
                )
            return cur.lastrowid

    # =========================================================================
    # 引擎設定與狀態
    # =========================================================================

    @staticmethod
    def _find_agy_cli() -> str | None:
        if os.path.isfile(AGY_CLI_DEFAULT_PATH):
            return AGY_CLI_DEFAULT_PATH
        return shutil.which("agy")

    @staticmethod
    def _get_sdk_version() -> str:
        try:
            return importlib.metadata.version("google-antigravity")
        except Exception:
            return "unknown"

    @staticmethod
    def get_effective_api_key() -> str:
        db_key = get_setting("gemini_api_key", "").strip()
        if db_key:
            return db_key
        return (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()

    @staticmethod
    def mask_api_key(key: str) -> str:
        if not key:
            return ""
        if len(key) <= 8:
            return "****"
        return f"{key[:4]}...{key[-4:]}"

    @classmethod
    def get_config_status(cls) -> dict[str, Any]:
        api_key = cls.get_effective_api_key()
        engine_mode = get_setting("ai_engine_mode", "sdk").strip() or "sdk"
        model = get_setting("ai_model", DEFAULT_AGY_MODEL).strip() or DEFAULT_AGY_MODEL
        cli_path = cls._find_agy_cli()
        return {
            "has_api_key": bool(api_key),
            "masked_api_key": cls.mask_api_key(api_key),
            "engine_mode": engine_mode,
            "model": model,
            "sdk_version": cls._get_sdk_version(),
            "cli_available": bool(cli_path),
            "cli_path": cli_path or "",
        }

    @classmethod
    def update_config(
        cls,
        api_key: str | None = None,
        engine_mode: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        if api_key is not None:
            cleaned = api_key.strip()
            if "..." not in cleaned:
                set_setting("gemini_api_key", cleaned)
        if engine_mode in ("sdk", "cli"):
            set_setting("ai_engine_mode", engine_mode)
        if model and model.strip():
            set_setting("ai_model", model.strip())
        return cls.get_config_status()

    @staticmethod
    def build_vehicle_context_summary(vehicle_id: int | None) -> str:
        """建構當前車輛的完整履歷與零件快照，注入於 System Instructions 中。"""
        today_str = datetime.date.today().isoformat()
        vehicles = VehicleModel.all()
        if not vehicles:
            return f"今日日期：{today_str}\n目前車庫尚無任何車輛資料。"

        target = VehicleModel.get(int(vehicle_id)) if vehicle_id else vehicles[0]
        if not target:
            target = vehicles[0]

        records = RecordModel.for_vehicle(target.id)
        parts = PartModel.for_vehicle(target.id)
        latest_odo = max(RecordModel.latest_odometer(target.id) or 0, target.current_odometer or 0)
        total_cost = round(sum(r.cost for r in records), 1)

        cat_summary_lines = []
        seen_cats = set()
        for r in records:
            for raw_cat in (r.categories or ["未分類"]):
                cat = (raw_cat or "未分類").strip() or "未分類"
                if cat not in seen_cats:
                    seen_cats.add(cat)
                    diff_km = max(0, latest_odo - r.odometer)
                    cat_summary_lines.append(
                        f"  - 【{cat}】最後保養：{r.date} @ {r.odometer:,} km "
                        f"（距今已行駛 {diff_km:,} km）｜規格：{r.oil_spec or '未填'}｜花費：${r.cost:g}"
                    )

        recent_lines = []
        for r in records[:20]:
            note_part = f"｜備註：{r.notes}" if r.notes else ""
            recent_lines.append(
                f"  - {r.date} | {r.odometer:,} km | {'、'.join(r.categories) or '未分類'} | 規格：{r.oil_spec or '-'} | ${r.cost:g}{note_part}"
            )

        part_lines = []
        for p in parts:
            pn = f" (料號: {p.part_number})" if p.part_number else ""
            spec = f" | 規格: {p.spec}" if p.spec else ""
            note = f" | 備註: {p.notes}" if p.notes else ""
            part_lines.append(
                f"  - 【{p.category or '通用'}】{p.name}{pn}{spec} | 參考價: ${p.reference_price:g}{note}"
            )

        gear_str = "有齒輪油" if target.has_gear_oil else "無齒輪油"
        fleet_brief = "、".join(
            f"{v.name} (ID={v.id}, {v.type}, 車牌:{v.license_plate or '未填'})" for v in vehicles
        )

        return (
            f"【系統時間】今日日期：{today_str}\n"
            f"【車庫全車隊清單】{fleet_brief}\n\n"
            f"【目前使用者正在檢視的焦點車輛】\n"
            f"- 車輛 ID：{target.id}\n"
            f"- 車輛名稱：{target.name}\n"
            f"- 車種：{target.type}（{gear_str}）\n"
            f"- 車牌號碼：{target.license_plate or '未設定'}\n"
            f"- 引擎號碼：{target.engine_number or '未設定'}\n"
            f"- 出廠年月：{target.manufacture_date or '未設定'}\n"
            f"- 發照日期：{target.issue_date or '未設定'}\n"
            f"- 預設油品/耗材規格：{target.default_spec or '未設定'}\n"
            f"- 最新紀錄里程數：{latest_odo:,} km\n"
            f"- 歷史保養總次數：{len(records)} 次｜累計總花費：NT$ {total_cost:,.1f} 元\n\n"
            f"【各保養項目距今里程統計（以最新里程 {latest_odo:,} km 計算）】\n"
            + ("\n".join(cat_summary_lines) if cat_summary_lines else "  (尚無任何保養紀錄)")
            + "\n\n【最近 20 筆保養履歷明細】\n"
            + ("\n".join(recent_lines) if recent_lines else "  (尚無任何保養紀錄)")
            + "\n\n【本車已建檔之常用原廠零件庫】\n"
            + ("\n".join(part_lines) if part_lines else "  (尚未建立常用原廠零件)")
        )

    @classmethod
    def build_system_instructions(
        cls,
        vehicle_id: int | None,
        prior_messages: list[dict[str, Any]] | None = None,
    ) -> str:
        context_block = cls.build_vehicle_context_summary(vehicle_id)
        history_block = ""
        if prior_messages:
            lines = []
            for m in prior_messages[-10:]:
                speaker = "車主提問" if m.get("role") == "user" else "AI 技師回覆"
                content = str(m.get("content") or "").strip()
                atts = m.get("attachments") or []
                att_note = (
                    " (附檔：" + "、".join(a.get("original_name", "") for a in atts) + ")"
                    if atts
                    else ""
                )
                if content or att_note:
                    lines.append(f"[{speaker}{att_note}]：\n{content}")
            if lines:
                history_block = (
                    "\n=== 本次對話串的先前問答紀錄（請延續上下文脈絡回答） ===\n"
                    + "\n\n".join(lines)
                    + "\n"
                )

        return (
            "你是「頂級黑手智慧車庫管理系統」的 AI 汽機車維修資訊助理，能協助整理車庫資料、查找技術資料與辨識附件；"
            "不可宣稱自己有實際維修年資，也不可把推測描述成已確認事實。\n\n"
            "### 你的專業職責與回答原則：\n"
            "1. **精準結合車庫實況**：回答時必須優先根據下方提供的【目前焦點車輛履歷與零件庫】數據進行個人化診斷。\n"
            "2. **圖片與文件深度辨識**：\n"
            "   - 若車主上傳**維修估價單 / 保養收據發票**：請幫車主逐項辨識「日期、里程數、施工項目、零件料號、單價與總金額」，並評估價格是否合理、是否有重複或漏做的保養項目。\n"
            "   - 若車主上傳**零件外盒 / 料號貼紙 / 機油瓶身**：請辨識「品牌、產品名稱、原廠料號 (Part No.)、黏度或規格」，並比對是否適用目前車輛。\n"
            "   - 若車主上傳**實車零件照片（如火星塞電極、輪胎胎紋、來令片厚度、皮帶裂痕、儀表板故障燈）**：請具體指出照片中的磨耗、積碳、油封滲油或故障燈號意義，並給出安全建議。\n"
            "   - 若車主上傳**PDF 保養手冊 / CSV / 文件**：請精準擷取文件中的保養週期表、扭力值、油量或規格數據。\n"
            "3. **善用工具查詢 (Function Calling)**：需要跨車查詢時，主動呼叫 `get_fleet_vehicles`、`get_vehicle_maintenance_records`、`get_vehicle_oem_parts` 或 `search_garage_history` 工具。\n"
            "4. **原廠料號與適配必須網路查證**：只要問題詢問原廠料號、零件是否適用、零件規格、扭力值或保養週期，"
            "回答前必須使用 `search_web` 搜尋，並用 `read_url_content` 閱讀來源頁面；不可只憑模型記憶或相似車款推測。\n"
            "   - 優先查找品牌／代理商的原廠零件目錄、官方手冊或官方公告；官方資料不足時才參考可信經銷商，"
            "且至少以兩個相互獨立的可靠來源交叉核對。拍賣頁、論壇或搜尋摘要不可單獨作為料號定案依據。\n"
            "   - 先確認車款、年份、版本／市場別及必要的車型代碼。資料不足會影響適配時，先詢問缺少資訊；"
            "不得把 K1 125 或其他車款的不同年式／版本視為相同。\n"
            "   - 只有來源明確列出該料號與適用車型時，才能將料號標示為「已查證」。"
            "若找不到可核對來源、來源互相矛盾或工具不可用，明確說「未能查證」，不要猜號碼。\n"
            "   - 提供料號時，同時列出來源名稱、可點擊網址及來源所列的適用車型／年份；"
            "清楚區分原廠料號、副廠替代料號與僅供比對的線索。\n"
            "5. **結構化清晰排版與安全**：善用重點條列、表格、粗體標示關鍵數據。煞車、輪胎、轉向、燃油或其他安全關鍵故障，"
            "不得僅憑照片或網路資料保證安全，應建議停駛或交由合格技師實車檢查。\n\n"
            "=== 以下為車庫即時資料庫快照 ===\n"
            f"{context_block}\n"
            f"{history_block}"
        )

    @classmethod
    async def _run_sdk_agent_async(
        cls,
        message: str,
        vehicle_id: int | None,
        api_key: str,
        model_name: str,
        conversation_id: str | None = None,
        prior_messages: list[dict[str, Any]] | None = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """使用官方 google-antigravity Python SDK (LocalAgentConfig + Agent + from_file 多模態輸入) 執行對話。"""
        from google.antigravity import (
            Agent,
            BuiltinTools,
            CapabilitiesConfig,
            LocalAgentConfig,
            SessionContinuationMode,
            from_bytes,
            from_file,
        )

        os.makedirs(AI_SESSIONS_DIR, exist_ok=True)
        os.makedirs(EMPTY_CLI_WS_DIR, exist_ok=True)
        system_instructions = cls.build_system_instructions(
            vehicle_id,
            prior_messages=None if conversation_id else prior_messages,
        )

        config_kwargs: dict[str, Any] = {
            "api_key": api_key,
            "model": model_name or DEFAULT_AGY_MODEL,
            "system_instructions": system_instructions,
            "tools": GARAGE_TOOLS,
            "save_dir": AI_SESSIONS_DIR,
            "workspaces": [EMPTY_CLI_WS_DIR],
            "capabilities": CapabilitiesConfig(
                disabled_tools=[
                    BuiltinTools.CREATE_FILE,
                    BuiltinTools.EDIT_FILE,
                    BuiltinTools.VIEW_FILE,
                    BuiltinTools.RUN_COMMAND,
                    BuiltinTools.FIND_FILE,
                    BuiltinTools.LIST_DIR,
                    BuiltinTools.SEARCH_DIR,
                ],
                # Keep SEARCH_WEB and READ_URL_CONTENT available for OEM part verification.
                enable_subagents=False,
            ),
        }

        if conversation_id:
            config_kwargs["conversation_id"] = conversation_id
            config_kwargs["session_continuation_mode"] = SessionContinuationMode.CREATE_OR_RESUME

        config = LocalAgentConfig(**config_kwargs)

        # 組裝多模態 Content（文字 + Image / Document 物件）
        prompt_parts: list[Any] = [message]
        executed_tools: list[str] = []

        for att in attachments or []:
            abs_path = att.get("abs_path") or os.path.join(MEDIA_DIR, att.get("filename", ""))
            orig_name = att.get("original_name", "")
            ext = os.path.splitext(orig_name)[1].lower()
            if not os.path.isfile(abs_path):
                continue
            try:
                canonical_mime = EXT_TO_CANONICAL_MIME.get(ext) or att.get("mime_type") or "text/plain"
                with open(abs_path, "rb") as f:
                    prompt_parts.append(from_bytes(f.read(), canonical_mime, description=orig_name))
                label = f"AI 視覺辨識 ({orig_name})" if att.get("is_image") else f"AI 文件解析 ({orig_name})"
                if label not in executed_tools:
                    executed_tools.append(label)
            except Exception as media_exc:
                logger.warning("轉換多模態附件失敗 (%s): %s", orig_name, media_exc)

        chat_input: Any = prompt_parts if len(prompt_parts) > 1 else message

        async with Agent(config) as agent:
            history_start = len(agent.conversation.history)
            response = await agent.chat(chat_input)
            reply_text = await response.text()
            active_conv_id = agent.conversation_id

            for step in agent.conversation.history[history_start:]:
                for tc in getattr(step, "tool_calls", []) or []:
                    t_name = getattr(tc, "name", "")
                    if t_name:
                        label = TOOL_DISPLAY_NAMES.get(t_name, t_name)
                        if label not in executed_tools:
                            executed_tools.append(label)

        return {
            "reply": (reply_text or "").strip(),
            "conversation_id": active_conv_id,
            "engine": "sdk",
            "engine_label": f"Antigravity SDK ({model_name})",
            "model": model_name,
            "tool_calls": executed_tools,
        }

    @classmethod
    def _run_cli_fallback(
        cls,
        message: str,
        vehicle_id: int | None,
        model_name: str,
        prior_messages: list[dict[str, Any]] | None = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """當使用者選擇 CLI OAuth 模式或尚未設定 GEMINI_API_KEY 時，透過本機已登入的 agy.exe 執行（支援圖片/PDF/文件辨識）。"""
        cli_path = cls._find_agy_cli()
        if not cli_path:
            raise RuntimeError(
                "尚未設定 GEMINI_API_KEY，且找不到本機 agy.exe。請點擊右上角「引擎設定」輸入 Gemini API Key。"
            )

        os.makedirs(EMPTY_CLI_WS_DIR, exist_ok=True)
        system_prompt = cls.build_system_instructions(vehicle_id, prior_messages=prior_messages)

        executed_tools = ["載入車庫即時快照"]
        attachment_instructions = ""
        os.makedirs(AI_SESSIONS_DIR, exist_ok=True)
        job_ws_dir = tempfile.mkdtemp(prefix="cli_job_", dir=AI_SESSIONS_DIR)

        try:
            if attachments:
                att_lines = []
                for att in attachments:
                    src_path = os.path.abspath(
                        att.get("abs_path") or os.path.join(MEDIA_DIR, os.path.basename(att.get("filename", "")))
                    )
                    orig_name = att.get("original_name", "檔案")
                    ext = os.path.splitext(orig_name)[1].lower()
                    is_img = bool(att.get("is_image"))
                    label = f"AI 視覺辨識 ({orig_name})" if is_img else f"AI 文件解析 ({orig_name})"
                    if label not in executed_tools:
                        executed_tools.append(label)

                    if ext in TEXT_INLINE_EXTS and os.path.isfile(src_path):
                        try:
                            with open(src_path, "r", encoding="utf-8", errors="replace") as f:
                                text_snippet = f.read(16000)
                            att_lines.append(
                                f"- 文字文件【{orig_name}】內容如下：\n```\n{text_snippet}\n```"
                            )
                            continue
                        except Exception:
                            pass

                    saved_name = os.path.basename(att.get("filename") or os.path.basename(src_path))
                    ws_path = os.path.join(job_ws_dir, saved_name)
                    try:
                        shutil.copy2(src_path, ws_path)
                    except OSError as copy_exc:
                        logger.warning("複製附件至 CLI workspace 失敗 (%s): %s", orig_name, copy_exc)
                        continue

                    kind_str = "圖片檔案" if is_img else "文件檔案 (PDF)"
                    att_lines.append(
                        f"- {kind_str}【{orig_name}】：完整路徑為 `{ws_path}`（請務必先檢視讀取此檔案內容以進行辨識與診斷）"
                    )

                if att_lines:
                    attachment_instructions = (
                        "\n=== 使用者本次隨附上傳的圖片 / 文件 ===\n"
                        + "\n".join(att_lines)
                        + "\n"
                    )

            full_prompt = (
                f"{system_prompt}\n"
                f"{attachment_instructions}\n"
                f"=== 使用者最新提問 ===\n{message}\n\n"
                "請根據上方車庫即時資料庫快照、隨附圖片/文件內容與對話脈絡，直接以繁體中文專業回覆使用者："
            )

            cmd = [
                cli_path,
                "-p",
                full_prompt,
                "--output-format",
                "text",
                "--disable-slash-commands",
                "--effort",
                "low",
            ]
            run_kwargs: dict[str, Any] = {
                "cwd": job_ws_dir,
                "capture_output": True,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "timeout": 150,
            }
            if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
                run_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

            proc = subprocess.run(cmd, **run_kwargs)
        finally:
            shutil.rmtree(job_ws_dir, ignore_errors=True)

        if proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"AGY CLI 執行失敗 (code {proc.returncode})：{err_msg[:300]}")

        reply_text = (proc.stdout or "").strip()
        return {
            "reply": reply_text,
            "conversation_id": None,
            "engine": "cli",
            "engine_label": "AGY CLI (OAuth 免金鑰模式)",
            "model": model_name,
            "tool_calls": executed_tools,
        }

    @classmethod
    def _ensure_session_for_chat(
        cls,
        vehicle_id: int | None,
        session_id: int | None,
        first_message: str,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """確保對話所屬的 ai_sessions 存在；若無或首次提問則自動建立/更新標題。"""
        vehicles = VehicleModel.all()
        resolved_vid = int(vehicle_id) if vehicle_id else (vehicles[0].id if vehicles else 1)

        if session_id:
            detail = cls.get_session_detail(int(session_id))
            if detail and detail["vehicle_id"] == resolved_vid:
                if not detail["messages"] and detail["title"] == "新對話":
                    new_title = _derive_session_title(first_message, attachments)
                    with db() as conn:
                        conn.execute(
                            "UPDATE ai_sessions SET title = ? WHERE id = ?",
                            (new_title, detail["id"]),
                        )
                    detail["title"] = new_title
                return detail

        new_title = _derive_session_title(first_message, attachments)
        return cls.create_session(resolved_vid, title=new_title)

    @classmethod
    def chat(
        cls,
        message: str,
        vehicle_id: int | None = None,
        conversation_id: str | None = None,
        session_id: int | None = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """執行 AI 汽機車維修助手對話（支援文字 + 圖片/文件多模態辨識），並持久化至 SQLite。"""
        user_msg = (message or "").strip()
        att_list = attachments or []
        if not user_msg and not att_list:
            raise ValueError("請輸入問題內容，或上傳要讓 AI 技師辨識的圖片／文件。")

        if not user_msg and att_list:
            user_msg = (
                "請幫我仔細辨識並分析上傳的圖片／文件內容（若為保養工單或收據請擷取日期、里程、項目與金額；"
                "若為零件外盒或料號貼紙請辨識名稱、原廠料號與規格；若為實車車況照片請診斷磨耗或異常狀況）。"
            )

        session_info = cls._ensure_session_for_chat(vehicle_id, session_id, user_msg, att_list)
        active_session_id = session_info["id"]
        resolved_vid = session_info["vehicle_id"]
        prior_messages = session_info.get("messages", [])
        effective_conv_id = conversation_id or session_info.get("sdk_conversation_id") or None

        # 先將使用者的提問與附件寫入資料庫
        cls._append_message(
            session_id=active_session_id,
            role="user",
            content=user_msg,
            attachments=att_list,
        )

        api_key = cls.get_effective_api_key()
        engine_mode = get_setting("ai_engine_mode", "sdk").strip() or "sdk"
        model_name = get_setting("ai_model", DEFAULT_AGY_MODEL).strip() or DEFAULT_AGY_MODEL

        try:
            res: dict[str, Any] | None = None
            if engine_mode == "sdk" and api_key:
                # wait_for 逾時會 cancel 內部 task，async with Agent 正常退出時會 kill localharness 子程序，
                # 避免 harness 卡死時執行緒 + 子程序永久洩漏、job 永遠停在 running
                try:
                    res = asyncio.run(
                        asyncio.wait_for(
                            cls._run_sdk_agent_async(
                                message=user_msg,
                                vehicle_id=resolved_vid,
                                api_key=api_key,
                                model_name=model_name,
                                conversation_id=effective_conv_id,
                                prior_messages=prior_messages,
                                attachments=att_list,
                            ),
                            timeout=SDK_CHAT_TIMEOUT_SECONDS,
                        )
                    )
                except (asyncio.TimeoutError, TimeoutError):
                    raise RuntimeError(
                        f"AI 引擎回應逾時（{SDK_CHAT_TIMEOUT_SECONDS} 秒）：可能為檔案辨識耗時過長或網路不穩，請稍後重試。"
                    )
            elif engine_mode == "cli" or (not api_key and cls._find_agy_cli()):
                res = cls._run_cli_fallback(
                    message=user_msg,
                    vehicle_id=resolved_vid,
                    model_name=model_name,
                    prior_messages=prior_messages,
                    attachments=att_list,
                )
                if engine_mode == "sdk" and not api_key:
                    res["engine_label"] = "AGY CLI (OAuth 自動備援)"
            else:
                raise RuntimeError(
                    "請先點擊對話窗右上角「引擎設定」輸入您的 GEMINI_API_KEY，"
                    "即可啟用 SDK 模式 (google-antigravity Python SDK)。"
                )

            cls._append_message(
                session_id=active_session_id,
                role="assistant",
                content=res.get("reply") or "(AI 未回傳文字內容)",
                tool_calls=res.get("tool_calls") or [],
                engine_label=res.get("engine_label") or "",
                sdk_conversation_id=res.get("conversation_id"),
            )

            res["session_id"] = active_session_id
            res["session_title"] = session_info["title"]
            return res

        except Exception as exc:
            err_text = f"**執行發生錯誤**：{exc}"
            cls._append_message(
                session_id=active_session_id,
                role="assistant",
                content=err_text,
                tool_calls=[],
                engine_label="系統提示",
            )
            raise

    @classmethod
    def start_async_chat(
        cls,
        message: str,
        vehicle_id: int | None = None,
        conversation_id: str | None = None,
        session_id: int | None = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """啟動背景非同步 AI 診斷任務（支援圖片與文件辨識），立即回傳 job_id 與 session_id。"""
        user_msg = (message or "").strip()
        att_list = attachments or []
        if not user_msg and not att_list:
            raise ValueError("請輸入問題內容，或上傳要讓 AI 技師辨識的圖片／文件。")

        effective_msg = user_msg or (
            "請幫我仔細辨識並分析上傳的圖片／文件內容（若為保養工單或收據請擷取日期、里程、項目與金額；"
            "若為零件外盒或料號貼紙請辨識名稱、原廠料號與規格；若為實車車況照片請診斷磨耗或異常狀況）。"
        )

        session_info = cls._ensure_session_for_chat(vehicle_id, session_id, effective_msg, att_list)
        active_session_id = session_info["id"]

        job_id = uuid.uuid4().hex
        now = time.time()

        with _JOBS_LOCK:
            expired = [k for k, v in _CHAT_JOBS.items() if now - v.get("created_at", now) > 900]
            for k in expired:
                _CHAT_JOBS.pop(k, None)

            _CHAT_JOBS[job_id] = {
                "job_id": job_id,
                "session_id": active_session_id,
                "session_title": session_info["title"],
                "status": "running",
                "created_at": now,
                "result": None,
                "error": None,
            }

        # 持久化 job 狀態：服務重啟後殘留的 pending 可被標記為 lost，
        # 前端輪詢時顯示「AI 回覆遺失，請重試」而非 404 卡死
        cls._start_job_in_db(job_id, active_session_id)

        def _worker():
            try:
                res = cls.chat(
                    message=effective_msg,
                    vehicle_id=session_info["vehicle_id"],
                    conversation_id=conversation_id,
                    session_id=active_session_id,
                    attachments=att_list,
                )
                with _JOBS_LOCK:
                    if job_id in _CHAT_JOBS:
                        _CHAT_JOBS[job_id]["status"] = "done"
                        _CHAT_JOBS[job_id]["result"] = res
                cls._finish_job_in_db(job_id, "done")
            except Exception as exc:
                logger.exception("AI 背景診斷任務失敗 (job_id=%s)", job_id)
                with _JOBS_LOCK:
                    if job_id in _CHAT_JOBS:
                        _CHAT_JOBS[job_id]["status"] = "error"
                        _CHAT_JOBS[job_id]["error"] = str(exc)
                cls._finish_job_in_db(job_id, "error", str(exc))

        _AI_EXECUTOR.submit(_worker)
        return {
            "job_id": job_id,
            "session_id": active_session_id,
            "session_title": session_info["title"],
            "status": "running",
        }

    @staticmethod
    def _start_job_in_db(job_id: str, session_id: int) -> None:
        try:
            with db() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO ai_jobs (job_id, session_id, status, created_at) VALUES (?, ?, 'pending', ?)",
                    (job_id, int(session_id), _now_str()),
                )
        except Exception:
            logger.exception("AI job pending 狀態寫入 DB 失敗 (job_id=%s)", job_id)

    @staticmethod
    def _finish_job_in_db(job_id: str, status: str, error: str = "") -> None:
        try:
            with db() as conn:
                conn.execute(
                    "UPDATE ai_jobs SET status = ?, error = ?, finished_at = ? WHERE job_id = ?",
                    (status, error or "", _now_str(), job_id),
                )
        except Exception:
            logger.exception("AI job 狀態更新 DB 失敗 (job_id=%s)", job_id)

    @classmethod
    def mark_stale_jobs_lost(cls) -> None:
        """服務啟動時呼叫：把上次關機/重啟前仍 pending 的 job 標記為 lost，並清理 7 天前已结束的 job 紀錄。"""
        try:
            cutoff = (datetime.datetime.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
            with db() as conn:
                conn.execute(
                    "UPDATE ai_jobs SET status = 'lost', error = 'AI 回覆遺失（服務重啟中斷），請重新提問。', finished_at = ? WHERE status = 'pending'",
                    (_now_str(),),
                )
                conn.execute(
                    "DELETE FROM ai_jobs WHERE status IN ('done', 'error', 'lost') AND created_at < ?",
                    (cutoff,),
                )
        except Exception:
            logger.exception("AI stale job 清理失敗")

    @classmethod
    def get_job_status(cls, job_id: str) -> dict[str, Any] | None:
        with _JOBS_LOCK:
            job = _CHAT_JOBS.get(job_id)
            if job:
                return dict(job)
        # 記憶體中沒有（已過期或服務重啟過）：回退查 DB 持久化狀態
        try:
            with db() as conn:
                row = conn.execute(
                    "SELECT session_id, status, error FROM ai_jobs WHERE job_id = ?",
                    (job_id,),
                ).fetchone()
        except Exception:
            return None
        if not row:
            return None
        # 記憶體已清掉但 DB 顯示完成：從該 session 重建結果，
        # 避免前端因 result=None 一直輪詢到逾時
        result = cls._reconstruct_job_result(row["session_id"]) if row["status"] == "done" else None
        return {
            "job_id": job_id,
            "session_id": row["session_id"],
            "status": row["status"],
            "result": result,
            "error": row["error"] or "",
        }

    @staticmethod
    def _reconstruct_job_result(session_id: int) -> dict[str, Any] | None:
        """從 DB 重建已完成 job 的結果（該 session 最後一則 assistant 訊息）。"""
        try:
            with db() as conn:
                sess = conn.execute(
                    "SELECT sdk_conversation_id FROM ai_sessions WHERE id = ?", (int(session_id),)
                ).fetchone()
                msg = conn.execute(
                    "SELECT content, tool_calls FROM ai_messages "
                    "WHERE session_id = ? AND role = 'assistant' ORDER BY id DESC LIMIT 1",
                    (int(session_id),),
                ).fetchone()
        except Exception:
            logger.exception("AI job 結果重建失敗 (session_id=%s)", session_id)
            return None
        if not msg:
            return None
        try:
            tools = json.loads(msg["tool_calls"] or "[]")
        except (TypeError, ValueError):
            tools = []
        return {
            "reply": msg["content"] or "",
            "conversation_id": (sess["sdk_conversation_id"] if sess else None) or None,
            "engine": "sdk",
            "engine_label": "Antigravity SDK",
            "tool_calls": tools,
            "session_id": int(session_id),
        }
