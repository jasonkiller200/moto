"""主區：每輛車的保養履歷 tab（統計 + 明細 + 紀錄操作）。"""
import os

import streamlit as st

from config import MEDIA_DIR
from ..controllers import RecordController
from . import flash


def render_tab(vehicle, records: list) -> None:
    if not records:
        st.info(f"目前【{vehicle.name}】尚無保養履歷，今天換油了嗎？快用手機拍一張上傳吧！")
        return

    col1, col2 = st.columns(2)
    col1.metric("累計保養次數", f"{len(records)} 次")
    col2.metric("累計保養花費", f"$ {sum(r.cost for r in records):,.1f} 元")

    rows = [
        {"日期": r.date, "里程數(km)": r.odometer, "保養項目": r.category,
         "規格": r.oil_spec, "花費": r.cost, "備註": r.notes}
        for r in records
    ]
    st.dataframe(rows, width="stretch")

    # ---------- 紀錄操作：選一筆 → 看照片 / 編輯 / 刪除 ----------
    st.subheader("🔍 紀錄操作（照片 / 編輯 / 刪除）")
    li_label = st.selectbox("選擇一筆紀錄", [r.label for r in records], key=f"act_{vehicle.id}")
    rec = next(r for r in records if r.label == li_label)

    c1, c2 = st.columns(2)
    with c1:
        if st.button("✏️ 編輯此紀錄", key=f"act_ed_{vehicle.id}"):
            st.session_state["edit_id"] = rec.id
            st.rerun()
    with c2:
        conf = st.checkbox("確認刪除", key=f"act_cf_{vehicle.id}")
        if st.button("🗑 刪除此紀錄", key=f"act_de_{vehicle.id}"):
            if not conf:
                st.error("請先勾選「確認刪除」")
            else:
                RecordController.delete(rec.id)
                if st.session_state.get("edit_id") == rec.id:
                    st.session_state.pop("edit_id", None)
                    st.session_state.pop("_prefilled_for", None)
                flash("success", f"🗑 已刪除紀錄：{rec.label}")
                st.rerun()

    # ---------- 照片 ----------
    if rec.photo_name:
        path = os.path.join(MEDIA_DIR, rec.photo_name)
        if os.path.exists(path):
            st.image(path, caption=f"{vehicle.name} 於 {rec.date} {rec.odometer} km 的保養紀錄憑證")
        else:
            st.caption("⚠️ 這筆紀錄的照片檔案已不存在（可能被手動刪除）。")
    else:
        st.caption("🚀 這筆紀錄沒有上傳照片憑證。")