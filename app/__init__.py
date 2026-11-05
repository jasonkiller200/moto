"""頂級黑手智慧車庫管理系統 — Flask MVC 應用程式工廠。"""
from flask import Flask, request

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

    @app.after_request
    def _disable_stale_cache(response):
        path = request.path or ""
        if path == "/" or path.startswith("/api/") or path.startswith("/static/js/") or path.startswith("/static/css/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    app.register_blueprint(page_bp)
    app.register_blueprint(api_bp)
    return app
