"""車輛管理：新增車輛、修改保養項目設定、刪除車輛。"""
import streamlit as st

from ..controllers import VehicleController
from config import VEHICLE_TYPES
from . import flash


def render(vehicles: list) -> None:
    with st.expander("🚗 車輛管理（新增 / 改設定 / 刪除）", expanded=False):
        c1, c2, c3 = st.columns(3)

        # ---------- 新增車輛 ----------
        with c1:
            st.subheader("➕ 新增車輛")
            n = st.text_input("車輛名稱", key="m_name", placeholder="例：我的汽車")
            t = st.selectbox("車種", VEHICLE_TYPES, key="m_type")
            g = st.checkbox("使用齒輪油（機車用）", value=True, key="m_gear", disabled=(t != "機車"))
            if st.button("新增車輛", key="m_add"):
                err = VehicleController.add(n, t, g and t == "機車")
                if err:
                    st.error(err)
                else:
                    st.session_state.pop("m_name", None)
                    flash("success", f"🚗 已新增車輛【{n.strip()}】")
                    st.rerun()

        # ---------- 修改設定 ----------
        with c2:
            st.subheader("⚙️ 修改設定")
            if not vehicles:
                st.caption("尚無車輛")
                return
            sel = st.selectbox("選一輛車", [v.name for v in vehicles], key="m_sel")
            v = next(x for x in vehicles if x.name == sel)
            cats = st.text_area("保養項目（每行一項）", value="\n".join(v.category_list), key="m_cats")
            spec = st.text_input("預設油品規格", value=v.default_spec, key="m_spec")
            gear2 = st.checkbox("使用齒輪油", value=v.has_gear_oil, key="m_gear2", disabled=(v.type != "機車"))
            if st.button("儲存設定", key="m_save"):
                items = [x.strip() for x in cats.splitlines() if x.strip()]
                err = VehicleController.update_settings(v.id, gear2 and v.type == "機車", items, spec)
                if err:
                    st.error(err)
                else:
                    flash("success", f"已更新【{v.name}】的保養設定")
                    st.rerun()

        # ---------- 刪除車輛 ----------
        with c3:
            st.subheader("🗑 刪除車輛")
            if not vehicles:
                st.caption("尚無車輛")
                return
            dsel = st.selectbox("要刪除的車輛（連同紀錄與照片）", [v.name for v in vehicles], key="m_del")
            conf = st.checkbox("我確認刪除這輛車及其所有紀錄", key="m_conf")
            if st.button("刪除車輛", key="m_delbtn"):
                v = next(x for x in vehicles if x.name == dsel)
                if not conf:
                    st.error("請先勾選「我確認刪除」")
                else:
                    VehicleController.delete(v.id)
                    flash("success", f"🗑 已刪除車輛【{v.name}】及其所有紀錄")
                    st.rerun()