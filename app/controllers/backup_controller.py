"""一鍵備份：以 SQLite online backup API 安全複製資料庫（WAL 下與主程式並行不衝突），
搭配所有媒體照片打包成時間戳 zip（存於 backups/ 目錄，僅保留最近 10 份）。"""
import os
import sqlite3
import threading
import uuid
import zipfile
from datetime import datetime

from config import BASE_DIR, DB_PATH, MEDIA_DIR

BACKUP_DIR = os.path.join(BASE_DIR, "backups")
MAX_BACKUPS = 10
BACKUP_PREFIX = "garage_backup_"
_BACKUP_LOCK = threading.Lock()


class BackupController:
    @staticmethod
    def create_backup() -> dict:
        """執行一次完整備份，回傳 {filename, size, mtime}。
        自動剔除明文 API Key、使用暫存檔原子替換並驗證 SQLite 快照完整性。
        """
        with _BACKUP_LOCK:
            os.makedirs(BACKUP_DIR, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            zip_name = f"{BACKUP_PREFIX}{stamp}.zip"
            zip_path = os.path.join(BACKUP_DIR, zip_name)
            if os.path.exists(zip_path):
                zip_name = f"{BACKUP_PREFIX}{stamp}_{uuid.uuid4().hex[:4]}.zip"
                zip_path = os.path.join(BACKUP_DIR, zip_name)

            tmp_db = f"{zip_path}.{uuid.uuid4().hex[:6]}.db.tmp"
            tmp_zip = f"{zip_path}.{uuid.uuid4().hex[:6]}.zip.tmp"

            try:
                # SQLite online backup API：分頁備份降低寫入鎖競爭，並確保取得一致快照
                src = sqlite3.connect(DB_PATH)
                try:
                    src.execute("PRAGMA busy_timeout=5000")
                    dst = sqlite3.connect(tmp_db)
                    try:
                        src.backup(dst, pages=100, sleep=0.05)
                        # 資安脫敏：備份檔不保留明文 Gemini API Key
                        try:
                            dst.execute("DELETE FROM settings WHERE key = 'gemini_api_key'")
                            dst.commit()
                        except sqlite3.OperationalError:
                            pass
                        check = dst.execute("PRAGMA quick_check").fetchone()
                        if not check or str(check[0]).lower() != "ok":
                            raise RuntimeError("備份資料庫快照完整性驗證失敗")
                    finally:
                        dst.close()
                finally:
                    src.close()

                with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.write(tmp_db, "garage_maintenance.db")
                    if os.path.isdir(MEDIA_DIR):
                        for root, _dirs, files in os.walk(MEDIA_DIR):
                            for fname in sorted(files):
                                full = os.path.join(root, fname)
                                arc = os.path.relpath(full, BASE_DIR).replace(os.sep, "/")
                                zf.write(full, arc)

                os.replace(tmp_zip, zip_path)
                return {
                    "filename": zip_name,
                    "size": os.path.getsize(zip_path),
                    "mtime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
            except Exception:
                for p in (tmp_zip, zip_path):
                    try:
                        if os.path.exists(p):
                            os.remove(p)
                    except OSError:
                        pass
                raise
            finally:
                try:
                    if os.path.exists(tmp_db):
                        os.remove(tmp_db)
                except OSError:
                    pass

    @staticmethod
    def prune_old_backups(keep: int = MAX_BACKUPS) -> None:
        """只保留最近 keep 份備份（檔名內含時間戳，字典序即時間序）。"""
        if not os.path.isdir(BACKUP_DIR):
            return
        zips = sorted(
            (f for f in os.listdir(BACKUP_DIR) if f.startswith(BACKUP_PREFIX) and f.endswith(".zip")),
            reverse=True,
        )
        for stale in zips[keep:]:
            try:
                os.remove(os.path.join(BACKUP_DIR, stale))
            except OSError:
                pass

    @staticmethod
    def list_backups() -> list[dict]:
        if not os.path.isdir(BACKUP_DIR):
            return []
        out = []
        for f in sorted(
            (f for f in os.listdir(BACKUP_DIR) if f.startswith(BACKUP_PREFIX) and f.endswith(".zip")),
            reverse=True,
        ):
            full = os.path.join(BACKUP_DIR, f)
            try:
                out.append({
                    "filename": f,
                    "size": os.path.getsize(full),
                    "mtime": datetime.fromtimestamp(os.path.getmtime(full)).strftime("%Y-%m-%d %H:%M"),
                })
            except OSError:
                continue
        return out

    @staticmethod
    def download_path(filename: str) -> str | None:
        """回傳合法的備份檔絕對路徑；非法或不存在回 None（防路徑穿越）。"""
        safe_name = os.path.basename(filename)
        if not safe_name.startswith(BACKUP_PREFIX) or not safe_name.endswith(".zip"):
            return None
        path = os.path.join(BACKUP_DIR, safe_name)
        return path if os.path.isfile(path) else None