"""Views 層：Flask Blueprint 路由註冊（頁面與 RESTful API）。"""
from .page_routes import page_bp
from .api_routes import api_bp

__all__ = ["page_bp", "api_bp"]
