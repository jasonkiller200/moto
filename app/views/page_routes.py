"""頁面與靜態媒體路由（Flask Views 層）。"""
import hashlib
import json
import os
from datetime import datetime

from flask import Blueprint, Response, jsonify, render_template, send_from_directory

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


# =============================================================================
# PWA：manifest、Service Worker、主機健康檢查
# =============================================================================
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(APP_DIR, "static")
INDEX_TEMPLATE = os.path.join(APP_DIR, "templates", "index.html")
SW_TEMPLATE = os.path.join(STATIC_DIR, "sw.js")
# 預快取的 static 子目錄（App Shell）
PRECACHE_DIRS = ("css", "js", "fonts", "icons")

MANIFEST = {
    "id": "/",
    "name": "頂級黑手智慧車庫管理系統",
    "short_name": "黑手車庫",
    "description": "家庭多車保養履歷、常用原廠零件庫與 AI 維修技師",
    "lang": "zh-Hant",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "orientation": "portrait",
    "background_color": "#0b0f17",
    "theme_color": "#0b0f17",
    "icons": [
        {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "/static/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
    "shortcuts": [
        {
            "name": "新增保養紀錄",
            "short_name": "新增保養",
            "url": "/?action=add_record",
            "icons": [{"src": "/static/icons/shortcut-record.png", "sizes": "96x96", "type": "image/png"}],
        },
        {
            "name": "AI 維修技師",
            "short_name": "AI 技師",
            "url": "/?action=open_ai",
            "icons": [{"src": "/static/icons/shortcut-ai.png", "sizes": "96x96", "type": "image/png"}],
        },
    ],
}


def _shell_files() -> list[str]:
    """回傳 App Shell 的 static 相對路徑清單（posix 格式，已排序）。"""
    files = []
    for sub in PRECACHE_DIRS:
        base = os.path.join(STATIC_DIR, sub)
        for root, _dirs, names in os.walk(base):
            for name in names:
                rel = os.path.relpath(os.path.join(root, name), STATIC_DIR).replace(os.sep, "/")
                files.append(rel)
    return sorted(files)


def _shell_version(files: list[str]) -> str:
    """依 App Shell 檔案（含 index.html、sw.js 本身）的路徑 / 大小 / 修改時間計算版本雜湊。"""
    h = hashlib.sha1()
    paths = [os.path.join(STATIC_DIR, f) for f in files] + [INDEX_TEMPLATE, SW_TEMPLATE]
    for p in paths:
        try:
            st = os.stat(p)
        except OSError:
            continue
        h.update(f"{p}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8"))
    return h.hexdigest()[:12]


@page_bp.route("/manifest.webmanifest")
def manifest():
    resp = Response(json.dumps(MANIFEST, ensure_ascii=False), mimetype="application/manifest+json")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@page_bp.route("/sw.js")
def service_worker():
    """Service Worker 必須由根路徑提供，作用域才能涵蓋整站。"""
    files = _shell_files()
    precache = ["/", "/favicon.svg", "/manifest.webmanifest"] + [f"/static/{f}" for f in files]
    with open(SW_TEMPLATE, "r", encoding="utf-8") as f:
        src = f.read()
    src = src.replace("__CACHE_VERSION__", _shell_version(files)).replace(
        "__PRECACHE_URLS__", json.dumps(precache, ensure_ascii=False)
    )
    resp = Response(src, mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@page_bp.route("/api/health")
def health():
    """手機端用來判斷「車庫主機是否在線」的輕量端點（離線同步前的探測）。"""
    resp = jsonify({"ok": True, "server_time": datetime.now().isoformat(timespec="seconds")})
    resp.headers["Cache-Control"] = "no-store"
    return resp

