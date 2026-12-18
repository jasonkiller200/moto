"""定期檢驗（車檢）到期日計算：依「道路交通安全規則」第 44 條現行版本（K0040013，115.11.06 修正）。

法源：
- 第 44 條「一、」：自用小客車、自用小客貨兩用車、大型重型機車（>250cc）
  或駕艙機車，出廠年份未滿五年免予定期檢驗；五年以上未滿十年每年至少一次；
  十年以上每年至少二次（每半年）。
- 第 44 條「四、」：其他自用車／營業車（LPG、CNG 燃料車、幼童專用車等），
  未滿五年每年一次、五年以上每年二次（較「一、」嚴格）。
- 第 44 條末段：已領牌照之「普通重型（≤250cc）及輕型機車」實施臨時檢驗，
  無定期車檢；但依環境部「機車排氣定期檢驗」規定，所有機車出廠滿五年後
  每年應排氣檢驗一次（檢驗期限 = 原發照月份 ± 1 月）。

本 app 的簡化與假設：
- 車齡基準日 = 初登記日（優先），未填時回退到發照日期（新車 ≈ 初登記日）；
  法規以「出廠年份」計算，本 app 以登記日近似。
- 汽車一律套用第一款「自用小客車」時程（個人車庫最常見情形）；
  若屬第四款車型（LPG/CNG 等）實際規定較嚴格，此處未區分。
- 機車依排氣量（cc）分流：
  - cc 未填或 >250cc → 第一款時程（5 年內免檢／5–10 年每年／10 年以上每半年）；
    大型重型機車同時受 EPA 排氣檢驗（滿 5 年每年），車檢時程較嚴格故可涵蓋。
  - cc ≤ 250 → 無定期車檢，僅 EPA 排氣檢驗時程（5 年內免、滿 5 年每年）。
- 下次到期日 = 最近一次「車檢完成日」+ 該時點應有的間隔；
  無車檢完成日時，以車齡基準日推算應屆期日（二手車等不知上次車檢時程的情境），
  且首屆期日已過仍無紀錄者視為逾期。
"""
from __future__ import annotations

import calendar
from datetime import date, datetime

SOON_DAYS = 30
EXEMPT_MONTHS = 60         # 出廠未滿 5 年免予定期檢驗（第 44 條一）
SEMI_MONTHS_FROM = 120     # 10 年以上改每半年檢驗（第 44 條一）
ANNUAL_INTERVAL_MONTHS = 12
SEMI_INTERVAL_MONTHS = 6
SMALL_BIKE_CC_LIMIT = 250  # 普通重型／輕型機車上限（≤250cc 無定期車檢）


def parse_date(raw: str | None) -> date | None:
    """容錯解析 YYYY-MM-DD、YYYY/MM/DD、YYYY.MM.DD、YYYY-MM、YYYY/MM、YYYY；失敗回傳 None。"""
    if not raw:
        return None
    text = str(raw).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y-%m", "%Y/%m", "%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _last_day(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def add_years(d: date, years: int) -> date:
    """加 N 年；2/29 無對應日時取 2/28。"""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


def add_months(d: date, months: int) -> date:
    """加 N 個月；原日超過目標月份末日時取該月末日（1/31 + 1 月 → 2/28）。"""
    total = d.year * 12 + (d.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    return date(year, month, min(d.day, _last_day(year, month)))


def _parse_cc(cc) -> int | None:
    """解析排氣量：空 / 0 / 無法解析 → None（視為未填）。"""
    try:
        value = int(str(cc).strip())
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _age_months(reg: date, at: date) -> int:
    """reg 至 at 的整月車齡（當日未滿則減 1 月；不負）。"""
    months = (at.year - reg.year) * 12 + (at.month - reg.month)
    if at.day < reg.day:
        months -= 1
    return max(0, months)


def _is_small_bike(v_type: str, cc) -> bool:
    """≤250cc 普通重型／輕型機車（無定期車檢，僅 EPA 排氣檢驗）。"""
    if v_type != "機車":
        return False
    parsed = _parse_cc(cc)
    return parsed is not None and parsed <= SMALL_BIKE_CC_LIMIT


def _interval_months(reg: date, at: date, v_type: str, cc) -> int | None:
    """車齡 at 時點應有的檢驗間隔（月）；None = 免檢期（尚未到定期檢驗）。"""
    age = _age_months(reg, at)
    if _is_small_bike(v_type, cc):
        # EPA 機車排氣定期檢驗：出廠滿 5 年每年一次（無每半年段）
        return ANNUAL_INTERVAL_MONTHS if age >= EXEMPT_MONTHS else None
    # 自小客車／>250cc 或排氣量未填之機車（第 44 條「一、」）
    if age < EXEMPT_MONTHS:
        return None
    return SEMI_INTERVAL_MONTHS if age >= SEMI_MONTHS_FROM else ANNUAL_INTERVAL_MONTHS


def inspection_status(
    first_reg_date: str,
    last_inspect_date: str,
    v_type: str,
    today: date | None = None,
    issue_date: str = "",
    cc=None,
) -> dict | None:
    """計算下次定期檢驗（車檢）到期日與狀態。

    車齡基準日：優先「初登記日」，未填時回退「發照日期」。
    回傳 {"due_date": "YYYY-MM-DD", "days_left": int, "status": "ok"|"soon"|"overdue",
    "kind": "定期車檢"|"排氣檢驗"}；初登記日與發照日期皆無、車型不適用
    （非汽車/機車）或日期格式錯誤時回傳 None（不顯示提醒）。
    """
    if v_type not in ("汽車", "機車"):
        return None
    reg = parse_date(first_reg_date) or parse_date(issue_date)
    if reg is None:
        return None

    today = today or date.today()
    last = parse_date(last_inspect_date)
    first_due = add_months(reg, EXEMPT_MONTHS)
    overdue = False

    if last is not None and last >= reg:
        # 以最近一次完成車檢為錨點：下次到期 = 完成日 + 該時點應有的間隔；
        # 若於 5 年免檢期內曾做過臨時／過戶檢驗，不應早於法定首檢日（first_due）。
        interval = _interval_months(reg, last, v_type, cc)
        if interval is None:
            due = max(add_months(last, ANNUAL_INTERVAL_MONTHS), first_due)
        else:
            due = add_months(last, interval)
    else:
        # 無有效車檢紀錄：以車齡基準日推算首屆期日（二手車等情境），
        # 首屆期日已過仍無紀錄 → 視為逾期，並持續往後推至下一期定期日
        due = first_due
        while due < today:
            due = add_months(due, _interval_months(reg, due, v_type, cc) or ANNUAL_INTERVAL_MONTHS)
        overdue = first_due < today

    days_left = (due - today).days
    status = "overdue" if (overdue or days_left < 0) else ("soon" if days_left <= SOON_DAYS else "ok")
    return {
        "due_date": due.isoformat(),
        "days_left": days_left,
        "status": status,
        "kind": "排氣檢驗" if _is_small_bike(v_type, cc) else "定期車檢",
    }