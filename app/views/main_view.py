"""主檢視：組裝整頁（run.py 呼叫這裡的 run()）。"""
import streamlit as st

from ..models import VehicleModel, RecordModel
from . import record_form_view, vehicle_mgmt_view, record_list_view


def run() -> None:
    st.set_page_config(page_title="雲端智慧黑手車庫", layout="wide")
    st.title("🏍️🚗 頂級黑手智慧車庫管理系統 (區網多車版)")

    # 一次性提示（新增/編輯/刪除後的成功訊息）
    if st.session_state.get("_flash"):
        kind, msg = st.session_state.pop("_flash")
        getattr(st, kind)(msg)

    vehicles = VehicleModel.all()
    if not vehicles:
        st.error("尚無車輛資料，請到「🚗 車輛管理」新增。")
        return

    record_form_view.render_form(vehicles)
    vehicle_mgmt_view.render(vehicles)

    st.header("📋 家族車隊保養履歷查詢")
    # key 讓選中的 tab 在 rerun（存紀錄等）後保留，不會跳回第一個
    tabs = st.tabs([v.name for v in vehicles], key="main_tab")
    for tab, v in zip(tabs, vehicles):
        with tab:
            record_list_view.render_tab(v, RecordModel.for_vehicle(v.id))