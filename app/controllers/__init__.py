"""Controllers 層：業務邏輯（不依賴前端框架，統一供 Flask Views 呼叫）。"""
from .record_controller import RecordController
from .vehicle_controller import VehicleController
from .part_controller import PartController
from .backup_controller import BackupController
from .ai_controller import AiController

__all__ = ["RecordController", "VehicleController", "PartController", "BackupController", "AiController"]
