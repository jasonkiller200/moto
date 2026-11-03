"""車輛常用原廠零件庫模型：實體 + CRUD（支援零件照片）。"""
from dataclasses import dataclass, field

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
        }


def _to_part(row) -> Part:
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
    )


class PartModel:
    @staticmethod
    def get(part_id: int) -> Part | None:
        with db() as conn:
            row = conn.execute("SELECT * FROM parts WHERE id=?", (part_id,)).fetchone()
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
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO parts (vehicle_id, name, part_number, category, spec, reference_price, photo_name, notes) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    fields["vehicle_id"],
                    fields["name"].strip(),
                    fields.get("part_number", "").strip(),
                    fields.get("category", "").strip(),
                    fields.get("spec", "").strip(),
                    float(fields.get("reference_price") or 0),
                    photo_col,
                    fields.get("notes", "").strip(),
                ),
            )
            return cur.lastrowid

    @staticmethod
    def update(part_id: int, fields: dict) -> None:
        photo_col = dump_photo_list(fields.get("photo_names", []))
        with db() as conn:
            conn.execute(
                "UPDATE parts SET vehicle_id=?, name=?, part_number=?, category=?, spec=?, "
                "reference_price=?, photo_name=?, notes=? WHERE id=?",
                (
                    fields["vehicle_id"],
                    fields["name"].strip(),
                    fields.get("part_number", "").strip(),
                    fields.get("category", "").strip(),
                    fields.get("spec", "").strip(),
                    float(fields.get("reference_price") or 0),
                    photo_col,
                    fields.get("notes", "").strip(),
                    part_id,
                ),
            )

    @staticmethod
    def photo_names(part_id: int) -> list[str]:
        part = PartModel.get(part_id)
        return list(part.photo_names) if part else []

    @staticmethod
    def delete(part_id: int) -> None:
        with db() as conn:
            conn.execute("DELETE FROM parts WHERE id=?", (part_id,))

