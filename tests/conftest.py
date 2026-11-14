"""pytest 設定：將專案根目錄加入 sys.path，讓測試可直接 import app / config。

於專案根目錄執行：.venv/Scripts/python.exe -m pytest
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)