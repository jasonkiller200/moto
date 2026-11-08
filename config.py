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


# =============================================================================
# 保養到期提醒：各保養項目的預設間距（公里 / 天），依車種分開設定
# 依保養項目名稱中的關鍵字匹配；km 或 days 為 0 表示該維度不提醒。
# 「其他」類型項目預設不提醒。未匹配到任何規則時使用該車種的通用預設。
# =============================================================================
MAINTENANCE_INTERVAL_RULES: dict[str, list[tuple[tuple[str, ...], int, int]]] = {
    # 機車（125c.c. 等級參考）：機油 / 齒輪油間距比汽車短
    "機車": [
        (("機油",), 1500, 180),             # 機油：每 1,500 km 或 6 個月
        (("齒輪油",), 6000, 365),           # 齒輪油：每 6,000 km 或 1 年
        (("火星塞", "火嘴"), 20000, 730),    # 火星塞：每 20,000 km 或 2 年
        (("傳動", "鏈條", "皮帶"), 10000, 365),  # 傳動系統：每 10,000 km 或 1 年
        (("濾網", "濾芯", "濾清器"), 10000, 365),
        (("輪胎", "胎壓", "煞車", "剎車"), 10000, 365),
        (("電瓶", "電池"), 0, 730),          # 電瓶：只看時間（2 年）
        (("冷氣",), 10000, 365),
    ],
    # 汽車
    "汽車": [
        (("機油",), 5000, 180),             # 機油：每 5,000 km 或 6 個月
        (("變速箱油", "齒輪油"), 40000, 1095),  # 變速箱油：每 40,000 km 或 3 年
        (("火星塞", "火嘴"), 30000, 1095),   # 火星塞：每 30,000 km 或 3 年
        (("濾網", "濾芯", "濾清器"), 10000, 365),
        (("輪胎", "胎壓", "煞車", "剎車"), 10000, 365),
        (("電瓶", "電池"), 0, 1095),         # 電瓶：只看時間（3 年）
        (("冷氣",), 10000, 365),
    ],
}

# 未匹配到任何規則的項目，使用該車種的通用預設間距
DEFAULT_MAINTENANCE_INTERVAL: dict[str, tuple[int, int]] = {
    "機車": (3000, 365),
    "汽車": (5000, 180),
}
# 名稱含這些字的項目預設「不提醒」（0, 0）
MAINTENANCE_DISABLED_KEYWORDS = ("其他",)


def default_maintenance_rules(categories, v_type: str = "機車") -> dict:
    """為各保養項目產生預設間距設定：{項目名: {"km": int, "days": int}}。

    依 v_type（「機車」/「汽車」）選用對應的規則表；無法辨識時以機車表為準。
    """
    key = str(v_type or "").strip()
    table = MAINTENANCE_INTERVAL_RULES.get(key, MAINTENANCE_INTERVAL_RULES["機車"])
    fallback = DEFAULT_MAINTENANCE_INTERVAL.get(key, DEFAULT_MAINTENANCE_INTERVAL["機車"])
    rules: dict = {}
    for cat in categories or []:
        cat = str(cat).strip()
        if not cat:
            continue
        km, days = fallback
        if any(k in cat for k in MAINTENANCE_DISABLED_KEYWORDS):
            km, days = 0, 0
        else:
            for keys, rule_km, rule_days in table:
                if any(k in cat for k in keys):
                    km, days = rule_km, rule_days
                    break
        rules[cat] = {"km": int(km), "days": int(days)}
    return rules