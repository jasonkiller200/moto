"""一鍵備份：以 SQLite online backup API 安全複製資料庫（WAL 下與主程式並行不衝突），
搭配所有媒體照片打包成時間戳 zip（存於 backups/ 目錄，僅保留最近 10 份）。"""
import os
import sqlite3
import zipfile
from datetime import datetime

from config import BASE_DIR, DB_PATH, MEDIA_DIR

BACKUP_DIR = os.path.join(BASE_DIR, "backups")
MAX_BACKUPS = 10
BACKUP_PREFIX = "garage_backup_"


class BackupController:
    @staticmethod
    def create_backup() -> dict:
        """執行一次完整備份，回傳 {filename, size, mtime}。"""
        os.makedirs(BACKUP_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_name = f"{BACKUP_PREFIX}{stamp}.zip"
        zip_path = os.path.join(BACKUP_DIR, zip_name)
        tmp_db = zip_path + ".db.tmp"

        try:
            # SQLite online backup API：即使 WAL 有其他連線在寫入也能取得一致快照
            src = sqlite3.connect(DB_PATH)
            try:
                dst = sqlite3.connect(tmp_db)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()

            try:
                with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.write(tmp_db, "garage_maintenance.db")
                    if os.path.isdir(MEDIA_DIR):
                        for root, _dirs, files in os.walk(MEDIA_DIR):
                            for fname in sorted(files):
                                full = os.path.join(root, fname)
                                arc = os.path.relpath(full, BASE_DIR).replace(os.sep, "/")
                                zf.write(full, arc)
            finally:
                try:
                    os.remove(tmp_db)
                except OSError:
                    pass

            return {
                "filename": zip_name,
                "size": os.path.getsize(zip_path),
                "mtime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        except Exception:
            # 失敗時清殘（避免半成品 zip 佔位）
            try:
                if os.path.exists(zip_path):
                    os.remove(zip_path)
            except OSError:
                pass
            raise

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