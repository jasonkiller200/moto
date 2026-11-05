"""AI 汽機車維修助手 Controller（方案 B：整合官方 google-antigravity Python SDK + 資料庫工具呼叫）。"""
from __future__ import annotations

import asyncio
import datetime
import importlib.metadata
import json
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from typing import Any

from config import BASE_DIR
from ..models import PartModel, RecordModel, VehicleModel, get_setting, set_setting

logger = logging.getLogger("moto_garage.ai")

AI_SESSIONS_DIR = os.path.join(BASE_DIR, ".ai_sessions")
EMPTY_CLI_WS_DIR = os.path.join(AI_SESSIONS_DIR, "empty_ws")
DEFAULT_AGY_MODEL = "gemini-3.8-flash"
AGY_CLI_DEFAULT_PATH = os.path.expanduser(r"~\.gemini\bin\agy.exe")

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


# =============================================================================
# Custom Python Tools for google-antigravity Agent (Option B Function Calling)
# =============================================================================

def get_fleet_vehicles() -> str:
    """查詢車庫內所有車輛的完整清單與基本資料（包含車輛 ID、名稱、車種、車牌號碼、引擎號碼、出廠年月、發照日期、最新里程與預設規格）。"""
    vehicles = VehicleModel.all()
    result = []
    for v in vehicles:
        records = RecordModel.for_vehicle(v.id)
        parts = PartModel.for_vehicle(v.id)
        latest_odo = RecordModel.latest_odometer(v.id) or 0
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
    latest_odo = RecordModel.latest_odometer(vehicle.id) or 0

    # 計算各保養分類最後一次施工的里程與日期
    last_by_category: dict[str, dict[str, Any]] = {}
    for r in records:  # records 已依 odometer DESC, date DESC 排序
        cat = (r.category or "未分類").strip()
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
            haystack = f"{r.category} {r.oil_spec} {r.notes} {r.date}".lower()
            if kw in haystack:
                matched_records.append({
                    "vehicle_id": v.id,
                    "vehicle_name": v.name,
                    "date": r.date,
                    "odometer_km": r.odometer,
                    "category": r.category,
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
}


class AiController:
    """整合 google-antigravity SDK (方案 B) 與車庫 SQLite 資料庫的 AI 維修助手控制器。"""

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
        latest_odo = RecordModel.latest_odometer(target.id) or 0
        total_cost = round(sum(r.cost for r in records), 1)

        # 各分類最近一次保養摘要
        cat_summary_lines = []
        seen_cats = set()
        for r in records:
            cat = (r.category or "未分類").strip()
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
                f"  - {r.date} | {r.odometer:,} km | {r.category} | 規格：{r.oil_spec or '-'} | ${r.cost:g}{note_part}"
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
    def build_system_instructions(cls, vehicle_id: int | None) -> str:
        context_block = cls.build_vehicle_context_summary(vehicle_id)
        return (
            "你是「頂級黑手智慧車庫管理系統」的 **AI 首席汽機車維修技師 (Master Mechanic AI)**。\n"
            "你擁有超過 20 年台灣機車（光陽 KYMCO、三陽 SYM、山葉 YAMAHA、Honda 等速克達與檔車）與家用汽車的實戰維修與保養經驗。\n\n"
            "### 你的專業職責與回答原則：\n"
            "1. **精準結合車庫實況**：回答時必須優先根據下方提供的【目前焦點車輛履歷與零件庫】數據（例如實際里程數、上次換機油/齒輪油/空濾/火星塞/傳動皮帶/煞車油的里程與日期、車牌、引擎號碼、出廠年月、已建檔的原廠料號）進行個人化診斷，切勿只給空泛的罐頭回答。\n"
            "2. **善用工具查詢 (Function Calling)**：若使用者詢問車庫中「其他車輛」的狀況、跨車比對、或需要查詢更完整的歷史紀錄與料號，請主動呼叫 `get_fleet_vehicles`、`get_vehicle_maintenance_records`、`get_vehicle_oem_parts` 或 `search_garage_history` 工具。\n"
            "3. **台灣在地黑手專業術語**：請使用繁體中文與台灣常見維修術語（如：機油、齒輪油、空濾、機油濾芯、火星塞、傳動皮帶、普利珠、大彈簧、離合器蹄片、來令片、煞車油、水箱精、電瓶、節流閥清洗、噴油嘴等）。\n"
            "4. **結構化清晰排版**：善用重點條列、表格、粗體標示「建議更換里程/時間」、「預估費用區間 (NT$)」、「DIY 注意事項或扭力數據」及「安全警示」。\n\n"
            "=== 以下為車庫即時資料庫快照 ===\n"
            f"{context_block}\n"
        )

    @classmethod
    async def _run_sdk_agent_async(
        cls,
        message: str,
        vehicle_id: int | None,
        api_key: str,
        model_name: str,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        """使用官方 google-antigravity Python SDK (LocalAgentConfig + Agent) 執行對話與 Python 工具呼叫。"""
        from google.antigravity import (
            Agent,
            BuiltinTools,
            CapabilitiesConfig,
            LocalAgentConfig,
            SessionContinuationMode,
        )

        os.makedirs(AI_SESSIONS_DIR, exist_ok=True)
        os.makedirs(EMPTY_CLI_WS_DIR, exist_ok=True)
        system_instructions = cls.build_system_instructions(vehicle_id)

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
                    BuiltinTools.RUN_COMMAND,
                    BuiltinTools.FIND_FILE,
                    BuiltinTools.LIST_DIR,
                    BuiltinTools.SEARCH_DIR,
                    BuiltinTools.VIEW_FILE,
                ],
                enable_subagents=False,
            ),
        }

        if conversation_id:
            config_kwargs["conversation_id"] = conversation_id
            config_kwargs["session_continuation_mode"] = SessionContinuationMode.CREATE_OR_RESUME

        config = LocalAgentConfig(**config_kwargs)

        async with Agent(config) as agent:
            history_start = len(agent.conversation.history)
            response = await agent.chat(message)
            reply_text = await response.text()
            active_conv_id = agent.conversation_id

            executed_tools: list[str] = []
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
    ) -> dict[str, Any]:
        """當使用者選擇 CLI OAuth 模式或尚未設定 GEMINI_API_KEY 時，透過本機已登入的 agy.exe 執行。
        優化重點：
        1. 於空白工作目錄 (EMPTY_CLI_WS_DIR) 執行，避免 agy.exe 掃描專案程式碼耗費 40~50 秒。
        2. 加上 `--effort low` 與 `CREATE_NO_WINDOW`，回應速度提升至 ~10 秒且完全不彈出黑視窗。
        """
        cli_path = cls._find_agy_cli()
        if not cli_path:
            raise RuntimeError(
                "尚未設定 GEMINI_API_KEY，且找不到本機 agy.exe。請點擊右上角「⚙️ 引擎設定」輸入 Gemini API Key。"
            )

        os.makedirs(EMPTY_CLI_WS_DIR, exist_ok=True)
        system_prompt = cls.build_system_instructions(vehicle_id)
        full_prompt = (
            f"{system_prompt}\n\n"
            f"=== 使用者提問 ===\n{message}\n\n"
            "請直接根據上方車庫即時資料庫快照，以繁體中文專業回覆使用者（不需搜尋或讀取任何磁碟檔案）："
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
            "cwd": EMPTY_CLI_WS_DIR,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": 120,
        }
        if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            run_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

        proc = subprocess.run(cmd, **run_kwargs)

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
            "tool_calls": ["載入車庫即時快照"],
        }

    @classmethod
    def chat(
        cls,
        message: str,
        vehicle_id: int | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        """執行 AI 汽機車維修助手對話（優先使用方案 B `google-antigravity` SDK）。"""
        user_msg = (message or "").strip()
        if not user_msg:
            raise ValueError("請輸入要詢問 AI 技師的問題內容。")

        api_key = cls.get_effective_api_key()
        engine_mode = get_setting("ai_engine_mode", "sdk").strip() or "sdk"
        model_name = get_setting("ai_model", DEFAULT_AGY_MODEL).strip() or DEFAULT_AGY_MODEL

        # 方案 B：使用官方 google-antigravity Python SDK
        if engine_mode == "sdk" and api_key:
            try:
                return asyncio.run(
                    cls._run_sdk_agent_async(
                        message=user_msg,
                        vehicle_id=vehicle_id,
                        api_key=api_key,
                        model_name=model_name,
                        conversation_id=conversation_id,
                    )
                )
            except Exception as exc:
                logger.exception("google-antigravity SDK 執行發生例外")
                raise RuntimeError(f"Antigravity SDK 執行失敗：{exc}") from exc

        # 若使用者選了 SDK 模式但尚未設定 API Key，且本機有已登入 OAuth 的 agy.exe，自動無縫降級
        if engine_mode == "cli" or (not api_key and cls._find_agy_cli()):
            try:
                res = cls._run_cli_fallback(
                    message=user_msg,
                    vehicle_id=vehicle_id,
                    model_name=model_name,
                )
                if engine_mode == "sdk" and not api_key:
                    res["engine_label"] = "AGY CLI (OAuth 自動備援)"
                return res
            except Exception as cli_exc:
                logger.warning("AGY CLI 備援執行失敗: %s", cli_exc)
                if not api_key:
                    raise RuntimeError(
                        "目前尚未設定 Gemini API Key，請點擊對話窗右上角「⚙️ 引擎設定」填入您的 GEMINI_API_KEY "
                        "以啟用方案 B (google-antigravity Python SDK 原生工具呼叫)。"
                    ) from cli_exc
                raise

        raise RuntimeError(
            "請先點擊對話窗右上角「⚙️ 引擎設定」輸入您的 GEMINI_API_KEY，"
            "即可啟用方案 B (google-antigravity Python SDK)。"
        )

    @classmethod
    def start_async_chat(
        cls,
        message: str,
        vehicle_id: int | None = None,
        conversation_id: str | None = None,
    ) -> str:
        """啟動背景非同步 AI 診斷任務，立即回傳 job_id 供手機/桌機輪詢（徹底解決手機區網長連線逾時斷線問題）。"""
        user_msg = (message or "").strip()
        if not user_msg:
            raise ValueError("請輸入要詢問 AI 技師的問題內容。")

        job_id = uuid.uuid4().hex
        now = time.time()

        with _JOBS_LOCK:
            # 清理超過 15 分鐘的舊任務
            expired = [k for k, v in _CHAT_JOBS.items() if now - v.get("created_at", now) > 900]
            for k in expired:
                _CHAT_JOBS.pop(k, None)

            _CHAT_JOBS[job_id] = {
                "job_id": job_id,
                "status": "running",
                "created_at": now,
                "result": None,
                "error": None,
            }

        def _worker():
            try:
                res = cls.chat(
                    message=user_msg,
                    vehicle_id=vehicle_id,
                    conversation_id=conversation_id,
                )
                with _JOBS_LOCK:
                    if job_id in _CHAT_JOBS:
                        _CHAT_JOBS[job_id]["status"] = "done"
                        _CHAT_JOBS[job_id]["result"] = res
            except Exception as exc:
                logger.exception("AI 背景診斷任務失敗 (job_id=%s)", job_id)
                with _JOBS_LOCK:
                    if job_id in _CHAT_JOBS:
                        _CHAT_JOBS[job_id]["status"] = "error"
                        _CHAT_JOBS[job_id]["error"] = str(exc)

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        return job_id

    @classmethod
    def get_job_status(cls, job_id: str) -> dict[str, Any] | None:
        with _JOBS_LOCK:
            job = _CHAT_JOBS.get(job_id)
            if not job:
                return None
            return dict(job)
