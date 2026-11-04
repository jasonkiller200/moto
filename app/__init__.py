"""頂級黑手智慧車庫管理系統 — Flask MVC 應用程式工廠。"""
from flask import Flask

from .models import init_db
from .views import api_bp, page_bp


def create_app() -> Flask:
    init_db()
    app = Flask(__name__, template_folder="templates", static_folder="static")
    # 支援單次上傳多張高畫質手機照片（上限 64MB）
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
    app.config["JSON_AS_ASCII"] = False
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

    app.register_blueprint(page_bp)
    app.register_blueprint(api_bp)
    return app
