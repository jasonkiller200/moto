"""全域設定：路徑、車種預設、首次啟動的預設車輛清單。"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 資料與照片儲存位置（固定於專案根目錄，不依賴執行時的 CWD）
DB_PATH = os.path.join(BASE_DIR, "garage_maintenance.db")
MEDIA_DIR = os.path.join(BASE_DIR, "maintenance_media")

VEHICLE_TYPES = ["機車", "汽車"]

# 各車種的保養項目預設（新增車輛時套用）
CATEGORY_PRESETS = {
    "car": ["機油/黑油芯", "變速箱油", "冷氣/空氣濾網", "電瓶", "輪胎/煞車", "火星塞", "其他保養"],
    "scooter_cvt": ["機油 (不用齒輪油)", "輪胎/胎壓", "空氣濾網", "火星塞", "傳動系統", "其他"],
    "scooter_gear": ["機油", "齒輪油", "輪胎/胎壓", "空氣濾網", "火星塞", "傳動系統", "其他"],
}

DEFAULT_SPEC = {
    "car": "5W-30 全合成",
    "scooter_cvt": "5W-30 JASO MB",
    "scooter_gear": "10W-40",
}

# 首次啟動的預設車輛：(名稱, 車種, 是否使用齒輪油)
DEFAULT_VEHICLES = [
    ("光陽 G7", "機車", False),
    ("我的汽車", "汽車", False),
    ("女友的機車", "機車", True),
]


def preset_key(v_type: str, has_gear_oil: bool) -> str:
    """由車種 + 齒輪油旗標回傳預設配置金鑰。"""
    if v_type == "汽車":
        return "car"
    return "scooter_gear" if has_gear_oil else "scooter_cvt"