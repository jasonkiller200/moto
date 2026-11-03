"""Models 層：資料庫與實體。"""
from .database import db, init_db
from .vehicle import Vehicle, VehicleModel
from .record import Record, RecordModel

__all__ = ["db", "init_db", "Vehicle", "VehicleModel", "Record", "RecordModel"]