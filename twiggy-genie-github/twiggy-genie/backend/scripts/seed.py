"""Load the official dataset. Safe to run again: rows are upserted by id.
Run from backend/:  python -m scripts.seed"""
import json
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert

from app.database import new_session
from app.models import Dish, Restaurant

DATA = Path(__file__).resolve().parents[2] / "data"


def upsert(db, model, rows):
    stmt = insert(model).values(rows)
    changes = {c.name: stmt.excluded[c.name] for c in model.__table__.columns if c.name != "id"}
    db.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=changes))


def seed() -> tuple[int, int]:
    restaurants = json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
    with new_session() as db:  # one transaction: all or nothing
        upsert(db, Restaurant, restaurants)
        for start in range(0, len(dishes), 500):
            upsert(db, Dish, dishes[start:start + 500])
        db.commit()
    return len(restaurants), len(dishes)


if __name__ == "__main__":
    print("Seeded %d restaurants and %d dishes" % seed())
