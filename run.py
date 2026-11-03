"""入口：專案根目錄執行 `python run.py`（預設綁定 0.0.0.0:8599 供區網手機與桌機連線）。"""
import os
from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8599"))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    print(f"🚗 頂級黑手智慧車庫管理系統啟動中： http://localhost:{port} (區網手機可連 0.0.0.0:{port})")
    app.run(host=host, port=port, debug=debug)
