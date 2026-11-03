"""側邊欄：保養紀錄新增／編輯表單。

widget 狀態策略：所有「程式化改值」（編輯回填、換車重設、存後重設）
都用明確指派 st.session_state[key]（不是 pop + value 參數）——
Streamlit client 端對 pop 後的 value 參數初始化不一定會重新渲染，
明確指派才會可靠地把新值同步到前端。
"""
from datetime import date

import streamlit as st

from ..controllers import RecordController
from ..models import RecordModel
from . import flash


def _defaults_for(vehicle) -> dict:
    """該車「新增紀錄模式」的表單預設值。里程預設 = 該車最近一次里程。"""
    return {
        "f_date": date.today(),
        "f_odometer": RecordModel.latest_odometer(vehicle.id) or 0,
        "f_category": vehicle.category_list[0] if vehicle.category_list else "",
        "f_spec": vehicle.default_spec,
        "f_cost": 0.0,
        "f_notes": "",
    }


def render_form(vehicles: list) -> None:
    with st.sidebar:
        st.header("➕ 車輛保養紀錄（新增／編輯）")
        if not vehicles:
            st.warning("尚無車輛，請先到主區「🚗 車輛管理」新增。")
            return

        names = [v.name for v in vehicles]

        # ---------- 存完／取消編輯後重設表單 ----------
        # 按鈕 handler 只能設旗標（彼時 widget 已實例化，直接改它的 key 會拋
        # StreamlitWidgetAlreadyInstantiatedError）；實際重設必須在 widget
        # 實例化之前，也就是這裡做。
        if st.session_state.pop("_reset_form", None):
            st.session_state.pop("edit_id", None)
            st.session_state.pop("_prefilled_for", None)
            st.session_state.pop("f_photo", None)
            vname_now = st.session_state.get("f_vehicle") or names[0]
            vehicle = next((v for v in vehicles if v.name == vname_now), vehicles[0])
            d = _defaults_for(vehicle)
            for k in ("f_odometer", "f_category", "f_spec", "f_cost", "f_notes"):
                st.session_state[k] = d[k]

        # ---------- 編輯模式偵測 ----------
        edit_rec = None
        edit_id = st.session_state.get("edit_id")
        if edit_id:
            edit_rec = RecordModel.get(edit_id)
            if edit_rec is None:  # 該紀錄已不存在
                st.session_state.pop("edit_id", None)
                st.session_state.pop("_prefilled_for", None)
                edit_rec = None
        if edit_rec:
            default_vehicle = next((v.name for v in vehicles if v.id == edit_rec.vehicle_id), names[0])
        else:
            default_vehicle = names[0]

        # 進入編輯 → 回填表單（明確指派，client 會重新渲染）
        if edit_rec is not None and st.session_state.get("_prefilled_for") != edit_rec.id:
            st.session_state["f_vehicle"] = default_vehicle
            st.session_state["f_date"] = edit_rec.date_obj
            st.session_state["f_odometer"] = edit_rec.odometer
            st.session_state["f_category"] = edit_rec.category
            st.session_state["f_spec"] = edit_rec.oil_spec
            st.session_state["f_cost"] = edit_rec.cost
            st.session_state["f_notes"] = edit_rec.notes
            st.session_state.pop("f_photo", None)
            st.session_state["_prefilled_for"] = edit_rec.id

        prev_vehicle = st.session_state.get("_form_vehicle")
        vname = st.selectbox("選擇車輛", names, index=names.index(default_vehicle), key="f_vehicle")
        st.session_state["_form_vehicle"] = vname
        vehicle = next(v for v in vehicles if v.name == vname)

        # 編輯模式下切換車輛 → 取消編輯
        if edit_rec and vname != default_vehicle:
            st.session_state.pop("edit_id", None)
            st.session_state.pop("_prefilled_for", None)
            edit_rec = None

        gear_note = ""
        if vehicle.type == "機車":
            gear_note = "（有齒輪油）" if vehicle.has_gear_oil else "（無齒輪油）"
        st.caption(f"目前車種類型：{vehicle.type}{gear_note}")

        options = list(vehicle.category_list)
        if edit_rec and edit_rec.category and edit_rec.category not in options:
            options.append(edit_rec.category)  # 舊紀錄的項目可能已不在清單
        if not options:
            st.warning("此車尚未設定保養項目，請到「🚗 車輛管理」新增。")
            return

        # 非編輯模式切換車輛 → 重設跟車輛有關的欄位為新車的預設
        if not edit_rec and prev_vehicle is not None and vname != prev_vehicle:
            d = _defaults_for(vehicle)
            for k in ("f_odometer", "f_category", "f_spec", "f_cost"):
                st.session_state[k] = d[k]

        # ---------- 各欄位預設值（value 參數 = 首次渲染的初始化；
        # 之後以 session_state 為準，上面的明確指派負責程式化改值）----------
        if edit_rec:
            d_date, d_odometer = edit_rec.date_obj, edit_rec.odometer
            d_category, d_spec = edit_rec.category, edit_rec.oil_spec
            d_cost, d_notes = edit_rec.cost, edit_rec.notes
        else:
            d = _defaults_for(vehicle)
            d_date, d_odometer = d["f_date"], d["f_odometer"]
            d_category, d_spec = d["f_category"], d["f_spec"]
            d_cost, d_notes = d["f_cost"], d["f_notes"]

        f_date = st.date_input("保養日期", value=d_date, key="f_date")
        f_odometer = st.number_input("當前里程數 (km)", min_value=0, value=d_odometer, step=100, key="f_odometer")
        f_category = st.selectbox(
            "項目類別", options,
            index=(options.index(d_category) if d_category in options else 0), key="f_category")
        f_spec = st.text_input("油品 / 零件規格", value=d_spec, key="f_spec")
        f_cost = st.number_input("花費金額 (元)", min_value=0.0, value=d_cost, step=0.5, format="%.1f", key="f_cost")
        f_notes = st.text_area("備註說明", value=d_notes, placeholder="請輸入本次保養心得或細節...", key="f_notes")
        f_photo = st.file_uploader("上傳發票憑證或施工相片", type=["jpg", "png", "jpeg"], key="f_photo")

        # ---------- 按鈕 ----------
        if edit_rec is not None:
            st.info(f"✏️ 正在編輯：{edit_rec.label}")
            if st.button("取消編輯", key="f_cancel"):
                st.session_state["_reset_form"] = True
                st.rerun()
            save_label = "💾 儲存編輯"
        else:
            save_label = "儲存本次紀錄"

        if st.button(save_label, key="f_save", width="stretch"):
            data = {
                "date": f_date,
                "odometer": int(f_odometer),
                "category": f_category,
                "oil_spec": f_spec,
                "cost": float(f_cost),
                "notes": f_notes,
            }
            try:
                RecordController.save(vehicle.id, data, f_photo, edit_rec.id if edit_rec else None)
            except Exception as e:
                st.error(f"儲存失敗：{e}")
                return
            # 存完重設表單：里程預設 = 該車最近里程（含剛存的這筆）
            st.session_state["_reset_form"] = True
            flash("success", f"🎉 {vehicle.name} 的 {int(f_odometer)} km 紀錄已儲存！")
            st.rerun()