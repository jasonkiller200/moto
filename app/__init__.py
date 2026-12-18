"""頂級黑手智慧車庫管理系統 — Flask MVC 應用程式工廠。"""
from flask import Flask, request

from .controllers import AiController
from .models import init_db
from .views import api_bp, page_bp


def create_app() -> Flask:
    init_db()
    # 重啟後把上次仍 pending 的 AI 背景任務標記為 lost（前端得以顯示「AI 回覆遺失」而非 404）
    AiController.mark_stale_jobs_lost()
    app = Flask(__name__, template_folder="templates", static_folder="static")
    # 支援單次上傳多張高畫質手機照片（上限 64MB）
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    # Flask 3：JSON 輸出保留中文（舊 config["JSON_AS_ASCII"] 在 Flask 3 已失效）
    app.json.ensure_ascii = False

    @app.after_request
    def _security_and_cache_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        path = request.path or ""
        if path == "/" or path.startswith("/api/") or path.startswith("/static/js/") or path.startswith("/static/css/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    app.register_blueprint(page_bp)
    app.register_blueprint(api_bp)
    return app
