"""頁面與靜態媒體路由（Flask Views 層）。"""
import os
from flask import Blueprint, Response, render_template, send_from_directory

from config import MEDIA_DIR

page_bp = Blueprint("pages", __name__)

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
    return send_from_directory(MEDIA_DIR, safe_name)


@page_bp.route("/favicon.ico")
def favicon():
    return Response(FAVICON_SVG, mimetype="image/svg+xml")

