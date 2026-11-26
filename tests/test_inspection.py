"""inspection 模型單測：依「道路交通安全規則」第 44 條現行規定計算車檢到期日（純函數，無資料庫）。

規則（K0040013，115.11.06 修正）：
- 汽車（自小客車）／機車 >250cc 或排氣量未填：未滿 5 年免檢；5–10 年每年；10 年以上每半年。
- 機車 ≤250cc：無定期車檢，僅 EPA 排氣檢驗（未滿 5 年免、滿 5 年每年）。
- 有「最近車檢完成日」時以完成日為錨點；無紀錄時依初登記日（回退發照日期）推算，首屆期日已過 → 逾期。
"""
from datetime import date

from app.models.inspection import (
    SOON_DAYS,
    add_months,
    add_years,
    inspection_status,
    parse_date,
)


# ---------------------------------------------------------------- parse_date
def test_parse_date_full():
    assert parse_date("2020-01-15") == date(2020, 1, 15)


def test_parse_date_slash():
    assert parse_date("2020/1/5") == date(2020, 1, 5)


def test_parse_date_dot():
    assert parse_date("2020.01.15") == date(2020, 1, 15)


def test_parse_date_year_month():
    assert parse_date("2020-01") == date(2020, 1, 1)


def test_parse_date_year_only():
    assert parse_date("2020") == date(2020, 1, 1)


def test_parse_date_invalid():
    assert parse_date("2020-13-40") is None
    assert parse_date("not-a-date") is None
    assert parse_date("") is None
    assert parse_date(None) is None


# ------------------------------------------------------------- 月份/年份運算
def test_add_months_end_of_month():
    assert add_months(date(2023, 1, 31), 1) == date(2023, 2, 28)
    assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months(date(2020, 1, 31), 12) == date(2021, 1, 31)


def test_add_months_60():
    assert add_months(date(2020, 1, 1), 60) == date(2025, 1, 1)


def test_add_months_feb29():
    assert add_months(date(2020, 2, 29), 60) == date(2025, 2, 28)


def test_add_years_feb29():
    assert add_years(date(2020, 2, 29), 1) == date(2021, 2, 28)


# ------------------------------------------------- 汽車：第 44 條「一、」時程
def test_car_under_5_years_exempt_until_5y():
    # 未滿 5 年免檢 → 到期日 = 初登記 + 5 年
    r = inspection_status("2023-01-01", "", "汽車", today=date(2025, 6, 1))
    assert r["due_date"] == "2028-01-01"
    assert r["status"] == "ok"
    assert r["kind"] == "定期車檢"


def test_car_5_to_10_years_annual():
    # 上次車檢 2025-01-01（車齡 6 年，5–10 年段）→ 每 12 個月
    r = inspection_status("2019-01-01", "2025-01-01", "汽車", today=date(2025, 6, 1))
    assert r["due_date"] == "2026-01-01"
    assert r["status"] == "ok"


def test_car_exactly_10y_semi_annual():
    # 車齡恰滿 10 年（120 個月）→ 轉每半年
    r = inspection_status("2015-01-01", "2025-01-01", "汽車", today=date(2025, 6, 1))
    assert r["due_date"] == "2025-07-01"


def test_car_119_months_still_annual():
    # 車齡 119 個月（未滿 10 年）→ 仍每 12 個月
    r = inspection_status("2015-01-01", "2024-12-01", "汽車", today=date(2025, 6, 1))
    assert r["due_date"] == "2025-12-01"


def test_car_no_record_rolls_forward_and_overdue():
    # 12 年車、無車檢紀錄 → 首屆期日（5 年）已過 → 逾期，到期日持續往後推（10 年後每半年）
    r = inspection_status("2013-01-01", "", "汽車", today=date(2025, 6, 1))
    assert r["status"] == "overdue"
    assert r["due_date"] == "2025-07-01"


def test_car_no_record_first_due_not_yet():
    # 4 年車、無紀錄 → 首屆期日（5 年）未到 → 正常
    r = inspection_status("2020-01-01", "", "汽車", today=date(2024, 6, 1))
    assert r["due_date"] == "2025-01-01"
    assert r["status"] == "ok"
    assert r["days_left"] == 214


# ---------------------------------------------- 機車 ≤250cc：EPA 排氣檢驗
def test_small_bike_under_5y_exempt():
    r = inspection_status("2023-01-01", "", "機車", today=date(2025, 6, 1), cc=125)
    assert r["due_date"] == "2028-01-01"
    assert r["kind"] == "排氣檢驗"


def test_small_bike_annual_5_to_10y():
    r = inspection_status("2019-01-01", "2025-01-01", "機車", today=date(2025, 6, 1), cc=125)
    assert r["due_date"] == "2026-01-01"
    assert r["kind"] == "排氣檢驗"


def test_small_bike_still_annual_after_10y():
    # 排氣檢驗沒有「10 年以上每半年」段 → 12 年車仍每年一次
    r = inspection_status("2013-01-01", "2025-01-01", "機車", today=date(2025, 6, 1), cc=125)
    assert r["due_date"] == "2026-01-01"


def test_small_bike_no_record_overdue():
    r = inspection_status("2018-01-01", "", "機車", today=date(2025, 6, 1), cc=125)
    assert r["status"] == "overdue"
    assert r["due_date"] == "2026-01-01"


def test_small_bike_exact_5y_boundary_soon():
    # 恰滿 5 年 → 今天到期（未逾），狀態 soon
    r = inspection_status("2020-01-01", "", "機車", today=date(2025, 1, 1), cc=125)
    assert r["due_date"] == "2025-01-01"
    assert r["days_left"] == 0
    assert r["status"] == "soon"


def test_cc_250_boundary_is_small():
    # 250cc 含屬「普通重型機車」→ 排氣檢驗軌
    r = inspection_status("2013-01-01", "2025-01-01", "機車", today=date(2025, 6, 1), cc=250)
    assert r["kind"] == "排氣檢驗"
    assert r["due_date"] == "2026-01-01"


# ------------------------------------------- 機車 >250cc / 排氣量未填：第 44 條「一、」
def test_large_bike_semi_annual_after_10y():
    r = inspection_status("2015-01-01", "2025-01-01", "機車", today=date(2025, 6, 1), cc=300)
    assert r["due_date"] == "2025-07-01"
    assert r["kind"] == "定期車檢"


def test_cc_251_uses_regular_track():
    r = inspection_status("2013-01-01", "2025-01-01", "機車", today=date(2025, 6, 1), cc=251)
    assert r["kind"] == "定期車檢"
    assert r["due_date"] == "2025-07-01"


def test_unknown_cc_treated_as_regular_track():
    # 排氣量未填 → 視為 >250cc（較嚴格）
    r = inspection_status("2015-01-01", "2025-01-01", "機車", today=date(2025, 6, 1), cc=None)
    assert r["kind"] == "定期車檢"
    assert r["due_date"] == "2025-07-01"


def test_cc_string_parsed():
    r = inspection_status("2013-01-01", "2025-01-01", "機車", today=date(2025, 6, 1), cc="150")
    assert r["kind"] == "排氣檢驗"


def test_cc_invalid_treated_as_unknown():
    r = inspection_status("2015-01-01", "2025-01-01", "機車", today=date(2025, 6, 1), cc="abc")
    assert r["kind"] == "定期車檢"


def test_cc_zero_treated_as_unknown():
    r = inspection_status("2015-01-01", "2025-01-01", "機車", today=date(2025, 6, 1), cc=0)
    assert r["kind"] == "定期車檢"


# ------------------------------------------------------------- 狀態邊界
def test_soon_at_30_days():
    r = inspection_status("2019-01-01", "2024-01-01", "汽車", today=date(2024, 12, 2))
    assert r["days_left"] == 30
    assert r["status"] == "soon"


def test_ok_at_31_days():
    r = inspection_status("2019-01-01", "2024-01-01", "汽車", today=date(2024, 12, 1))
    assert r["days_left"] == 31
    assert r["status"] == "ok"


def test_overdue_negative_days():
    r = inspection_status("2019-01-01", "2024-01-01", "汽車", today=date(2025, 6, 1))
    assert r["days_left"] == -151
    assert r["status"] == "overdue"


def test_soon_days_constant():
    assert SOON_DAYS == 30


# ------------------------------------------------------- 發照日期回退
def test_issue_date_fallback():
    # 初登記留空、無車檢紀錄 → 以發照日期為車齡基準（未滿 5 年免檢）
    r = inspection_status("", "", "汽車", today=date(2024, 6, 1), issue_date="2020-01-01")
    assert r["due_date"] == "2025-01-01"


def test_first_reg_takes_precedence():
    r = inspection_status("2021-01-01", "", "汽車", today=date(2024, 6, 1), issue_date="2020-01-01")
    assert r["due_date"] == "2026-01-01"


def test_issue_date_fallback_with_last_inspection():
    # 發照 2020-01-01，上次車檢 2024-06-01（車齡 4 年 5 月，免檢期）→ 保守取 12 個月
    r = inspection_status("", "2024-06-01", "汽車", today=date(2024, 7, 1), issue_date="2020-01-01")
    assert r["due_date"] == "2025-06-01"


def test_issue_date_fallback_bike():
    r = inspection_status("", "", "機車", today=date(2024, 6, 1), issue_date="2020-01-01")
    assert r["due_date"] == "2025-01-01"
    assert r["kind"] == "定期車檢"


# ------------------------------------------------------------- 驗證
def test_no_dates_returns_none():
    assert inspection_status("", "", "汽車") is None


def test_invalid_dates_return_none():
    assert inspection_status("bad", "", "汽車") is None


def test_invalid_last_inspection_falls_back():
    # 最近車檢日格式錯誤 → 視為無車檢紀錄，回退到初登記日時程
    r = inspection_status("2020-01-01", "not-a-date", "汽車", today=date(2024, 6, 1))
    assert r["due_date"] == "2025-01-01"


def test_unknown_type_returns_none():
    assert inspection_status("2020-01-01", "", "拖車", today=date(2024, 6, 1)) is None


def test_last_before_reg_falls_back():
    # 異常資料（車檢日早於初登記日）→ 回退到初登記日時程
    r = inspection_status("2020-01-01", "2019-06-01", "汽車", today=date(2024, 6, 1))
    assert r["due_date"] == "2025-01-01"