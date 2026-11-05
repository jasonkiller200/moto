"""入口：專案根目錄執行 `python run.py`（預設綁定 0.0.0.0:8599 供區網手機與桌機連線）。
亦支援由 `pythonw.exe run.py` 於背景無視窗模式啟動（自動寫入 server.log 與 server.pid）。
"""
import logging
from logging.handlers import RotatingFileHandler
import os
import socket
import subprocess
import sys

# 在 Windows 背景服務 (pythonw.exe) 下，強制所有 subprocess.Popen 預設帶入 CREATE_NO_WINDOW，
# 徹底防止 google-antigravity SDK (localharness.exe) 或 agy.exe 每次問答時彈出黑色 cmd 視窗。
if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
    _orig_popen_init = subprocess.Popen.__init__

    def _silent_popen_init(self, *args, **kwargs):
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        _orig_popen_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _silent_popen_init


from app import create_app
from config import BASE_DIR

LOG_PATH = os.path.join(BASE_DIR, "server.log")
PID_PATH = os.path.join(BASE_DIR, "server.pid")


def _setup_logging() -> None:
    handler = RotatingFileHandler(LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8")
    formatter = logging.Formatter("[%(asctime)s] %(levelname)s: %(message)s")
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(handler)

    # 若以 pythonw.exe 執行（無主控台視窗），強制將 stdout / stderr 導向 server.log，
    # 避免 Windows pythonw 緩衝區滿 4KB 時因無效 console handle 拋出 OSError 崩潰。
    is_pythonw = sys.executable.lower().endswith("pythonw.exe")
    if is_pythonw or sys.stdout is None or sys.stderr is None:
        log_stream = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
        sys.stdout = log_stream
        sys.stderr = log_stream


def _is_port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


app = create_app()

if __name__ == "__main__":
    _setup_logging()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8599"))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"

    if not debug and _is_port_in_use(port):
        logging.info("Port %d 已在使用中，服務已在背景執行。", port)
        sys.exit(0)

    try:
        with open(PID_PATH, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass

    logging.info("頂級黑手智慧車庫管理系統啟動： http://localhost:%d (LAN: 0.0.0.0:%d, PID=%d)", port, port, os.getpid())
    try:
        print(f"[MotoGarage] Server running on http://localhost:{port} (0.0.0.0:{port})")
    except Exception:
        pass

    app.run(host=host, port=port, debug=debug, threaded=True)
