"""Views 層：Streamlit UI（只負責呈現，業務邏輯放 controllers）。"""
import streamlit as st


def flash(kind: str, msg: str) -> None:
    """存一次性的提示訊息，下次 rerun 時在主區頂端顯示。"""
    st.session_state["_flash"] = (kind, msg)