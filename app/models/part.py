"""車輛常用原廠零件庫模型：實體 + CRUD（支援零件照片與庫存數量）。"""
from dataclasses import dataclass, field
from datetime import datetime

from .database import db, parse_photo_list, dump_photo_list


@dataclass
class Part:
    id: int
    vehicle_id: int
    name: str
    part_number: str = ""
    category: str = ""
    spec: str = ""
    reference_price: float = 0.0
    photo_names: list[str] = field(default_factory=list)
    notes: str = ""
    stock_qty: int = 0
    reorder_point: int = 0
    client_uuid: str = ""

    @property
    def low_stock(self) -> bool:
        """已達補貨門檻（門檻 > 0 且目前庫存 <= 門檻）。"""
        return self.reorder_point > 0 and self.stock_qty <= self.reorder_point

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "vehicle_id": self.vehicle_id,
            "name": self.name,
            "part_number": self.part_number,
            "category": self.category,
            "spec": self.spec,
            "reference_price": self.reference_price,
            "photo_names": list(self.photo_names),
            "photo_urls": [f"/media/{p}" for p in self.photo_names],
            "notes": self.notes,
            "stock_qty": self.stock_qty,
            "reorder_point": self.reorder_point,
            "low_stock": self.low_stock,
            "client_uuid": self.client_uuid,
        }


def _to_part(row) -> Part:
    keys = row.keys()
    return Part(
        id=row["id"],
        vehicle_id=row["vehicle_id"],
        name=row["name"] or "",
        part_number=row["part_number"] or "",
        category=row["category"] or "",
        spec=row["spec"] or "",
        reference_price=float(row["reference_price"] or 0),
        photo_names=parse_photo_list(row["photo_name"]),
        notes=row["notes"] or "",
        stock_qty=int(row["stock_qty"]) if "stock_qty" in keys else 0,
        reorder_point=int(row["reorder_point"]) if "reorder_point" in keys else 0,
        client_uuid=(row["client_uuid"] or "") if "client_uuid" in keys else "",
    )


class PartModel:
    @staticmethod
    def get(part_id: int) -> Part | None:
        with db() as conn:
            row = conn.execute("SELECT * FROM parts WHERE id=?", (part_id,)).fetchone()
        return _to_part(row) if row else None

    @staticmethod
    def get_by_client_uuid(client_uuid: str) -> Part | None:
        token = str(client_uuid or "").strip()
        if not token:
            return None
        with db() as conn:
            row = conn.execute("SELECT * FROM parts WHERE client_uuid=?", (token,)).fetchone()
        return _to_part(row) if row else None

    @staticmethod
    def for_vehicle(vehicle_id: int) -> list[Part]:
        with db() as conn:
            rows = conn.execute(
                "SELECT * FROM parts WHERE vehicle_id=? ORDER BY category ASC, name ASC, id DESC",
                (vehicle_id,),
            ).fetchall()
        return [_to_part(r) for r in rows]

    @staticmethod
    def create(fields: dict) -> int:
        photo_col = dump_photo_list(fields.get("photo_names", []))
        client_uuid = str(fields.get("client_uuid") or "").strip()
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO parts "
                "(vehicle_id, name, part_number, category, spec, reference_price, photo_name, notes, stock_qty, reorder_point, client_uuid) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    fields["vehicle_id"],
                    fields["name"].strip(),
                    fields.get("part_number", "").strip(),
                    fields.get("category", "").strip(),
                    fields.get("spec", "").strip(),
                    float(fields.get("reference_price") or 0),
                    photo_col,
                    fields.get("notes", "").strip(),
                    max(0, int(fields.get("stock_qty") or 0)),
                    max(0, int(fields.get("reorder_point") or 0)),
                    client_uuid,
                ),
            )
            return cur.lastrowid

    @staticmethod
    def update(part_id: int, fields: dict) -> None:
        photo_col = dump_photo_list(fields.get("photo_names", []))
        with db() as conn:
            conn.execute(
                "UPDATE parts SET vehicle_id=?, name=?, part_number=?, category=?, spec=?, "
                "reference_price=?, photo_name=?, notes=?, stock_qty=?, reorder_point=? WHERE id=?",
                (
                    fields["vehicle_id"],
                    fields["name"].strip(),
                    fields.get("part_number", "").strip(),
                    fields.get("category", "").strip(),
                    fields.get("spec", "").strip(),
                    float(fields.get("reference_price") or 0),
                    photo_col,
                    fields.get("notes", "").strip(),
                    max(0, int(fields.get("stock_qty") or 0)),
                    max(0, int(fields.get("reorder_point") or 0)),
                    part_id,
                ),
            )

    @staticmethod
    def set_stock(part_id: int, qty: int) -> Part | None:
        """直接更新零件庫存數量（卡片上的 +/- 快調用）。找不到回 None。"""
        with db() as conn:
            cur = conn.execute("UPDATE parts SET stock_qty=? WHERE id=?", (max(0, int(qty)), part_id))
            if cur.rowcount == 0:
                return None
        return PartModel.get(part_id)

    @staticmethod
    def adjust_stock(part_id: int, delta: int, client_uuid: str = "") -> Part | None:
        """以增減量原子更新零件庫存（支援離線佇列去重 client_uuid）。最低歸零，找不到回 None。"""
        token = str(client_uuid or "").strip()
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            exists = conn.execute("SELECT 1 FROM parts WHERE id=?", (part_id,)).fetchone()
            if not exists:
                return None
            if token:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO sync_mutations (client_uuid, created_at) VALUES (?,?)",
                    (token, datetime.now().isoformat(timespec="seconds")),
                )
                if cur.rowcount == 0:
                    row = conn.execute("SELECT * FROM parts WHERE id=?", (part_id,)).fetchone()
                    return _to_part(row) if row else None
            conn.execute(
                "UPDATE parts SET stock_qty = MAX(0, stock_qty + ?) WHERE id=?",
                (int(delta), part_id),
            )
            row = conn.execute("SELECT * FROM parts WHERE id=?", (part_id,)).fetchone()
            return _to_part(row) if row else None

    @staticmethod
    def photo_names(part_id: int) -> list[str]:
        part = PartModel.get(part_id)
        return list(part.photo_names) if part else []

    @staticmethod
    def delete(part_id: int) -> None:
        with db() as conn:
            conn.execute("DELETE FROM parts WHERE id=?", (part_id,))