"""入口：專案根目錄執行 `streamlit run run.py`。"""
from app.models import init_db
from app.views.main_view import run

init_db()  # 建表 + 遷移 + 首次 seed（冪等）
run()