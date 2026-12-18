"""入口：專案根目錄執行 `python run.py`（預設綁定 0.0.0.0:8599 供區網手機與桌機連線）。
亦支援由 `pythonw.exe run.py` 於背景無視窗模式啟動（自動寫入 server.log 與 server.pid）。
"""
import logging
from logging.handlers import RotatingFileHandler
import os
import socket
import sys

# Windows 背景服務 (pythonw.exe) 下「所有 subprocess.Popen 預設帶 CREATE_NO_WINDOW」的
# patch 統一放在 app/controllers/ai_controller.py（含 _no_window_patched 防重複標記）；
# 此處不再 patch，避免 import app 之前先包一層、導致 ai_controller 再包一層（雙重 wrap）。
from app import create_app
from config import BASE_DIR

LOG_PATH = os.path.join(BASE_DIR, "server.log")
PID_PATH = os.path.join(BASE_DIR, "server.pid")


class _LoggingStream:
    """將 pythonw.exe 下的 stdout / stderr 轉寫至 logging，避免重複開啟 server.log 鎖死輪轉。"""

    def __init__(self, logger: logging.Logger, level: int) -> None:
        self._logger = logger
        self._level = level

    def write(self, msg: str) -> int:
        if msg and msg.strip():
            self._logger.log(self._level, msg.rstrip())
        return len(msg or "")

    def flush(self) -> None:
        pass


def _setup_logging() -> None:
    handler = RotatingFileHandler(LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8")
    formatter = logging.Formatter("[%(asctime)s] %(levelname)s: %(message)s")
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    if not any(isinstance(h, RotatingFileHandler) and getattr(h, "baseFilename", None) == handler.baseFilename for h in root_logger.handlers):
        root_logger.addHandler(handler)

    # 若以 pythonw.exe 執行（無主控台視窗），將 stdout / stderr 轉導至 logging，
    # 由 RotatingFileHandler 獨佔 server.log handle，避免 Windows 輪轉時發生 WinError 32。
    is_pythonw = sys.executable.lower().endswith("pythonw.exe")
    if is_pythonw or sys.stdout is None or sys.stderr is None:
        sys.stdout = _LoggingStream(logging.getLogger("stdout"), logging.INFO)
        sys.stderr = _LoggingStream(logging.getLogger("stderr"), logging.ERROR)


def _is_port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


if __name__ == "__main__":
    _setup_logging()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8599"))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"

    if not debug and _is_port_in_use(port):
        logging.info("Port %d 已在使用中，服務已在背景執行。", port)
        sys.exit(0)

    # 確認 port 未被佔用後才初始化 app，避免誤開第二實例時將線上執行中的 AI 任務標記為 lost
    app = create_app()

    try:
        with open(PID_PATH, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass

    logging.info("頂級黑手智慧車庫管理系統啟動： http://localhost:%d (HOST: %s:%d, PID=%d)", port, host, port, os.getpid())
    try:
        print(f"[MotoGarage] Server running on http://localhost:{port} ({host}:{port})")
    except Exception:
        pass

    if debug:
        # 除錯模式：Flask 開發伺服器（含 reloader，僅供開發，不建議長期運行）
        app.run(host=host, port=port, debug=debug, threaded=True)
    else:
        # 生產模式：waitress 多執行緒 WSGI 伺服器（與 Flask 64MB 上傳上限對齊）
        from waitress import serve
        serve(app, host=host, port=port, threads=8, max_request_body_size=64 * 1024 * 1024, channel_timeout=60)
