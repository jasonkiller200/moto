"""頁面與靜態媒體路由（Flask Views 層）。"""
import os
from flask import Blueprint, Response, render_template, send_from_directory

from config import MEDIA_DIR

page_bp = Blueprint("pages", __name__)

# 圖片白名單 + 明確 MIME 對應（與 record_controller.ALLOWED_MEDIA_EXTS 一致；
# Windows 登錄檔可能缺 webp 等型別，mimetypes.guess_type 會回 None → 圖片被當 octet-stream）
IMAGE_MIME_BY_EXT = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
}

FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="14" fill="#0f172a"/>
  <path d="M16 40l6-16h20l6 16" fill="none" stroke="#38bdf8" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
  <rect x="12" y="38" width="40" height="12" rx="5" fill="#38bdf8"/>
  <circle cx="20" cy="50" r="6" fill="#f8fafc" stroke="#0f172a" stroke-width="3"/>
  <circle cx="44" cy="50" r="6" fill="#f8fafc" stroke="#0f172a" stroke-width="3"/>
  <path d="M26 16h12l-3 6h-6z" fill="#f59e0b"/>
</svg>"""


@page_bp.route("/")
def index():
    return render_template("index.html")


@page_bp.route("/media/<path:filename>")
def serve_media(filename: str):
    safe_name = os.path.basename(filename)
    resp = send_from_directory(MEDIA_DIR, safe_name)
    # 防範 MIME 嗅探：非圖片內容一律強制下載（擋住 .html/.svg 被當可執行內容渲染 → 儲存型 XSS）
    resp.headers["X-Content-Type-Options"] = "nosniff"
    ext = os.path.splitext(safe_name)[1].lower()
    if ext in IMAGE_MIME_BY_EXT:
        resp.headers["Content-Type"] = IMAGE_MIME_BY_EXT[ext]
    else:
        resp.headers["Content-Type"] = "application/octet-stream"
        resp.headers["Content-Disposition"] = "attachment"
    return resp


# /favicon.svg 為正式位址（內容即 SVG）；/favicon.ico 保留為別名，
# 兼容瀏覽器未讀取 <link> 時自動請求 /favicon.ico 的預設行為
@page_bp.route("/favicon.ico")
@page_bp.route("/favicon.svg")
def favicon():
    return Response(FAVICON_SVG, mimetype="image/svg+xml")

