"""Insert missing rows from the official dataset without changing existing rows.

Run from backend/:  python -m scripts.seed --plan
                    python -m scripts.seed
"""
import argparse
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.database import new_session
from app.models import Dish, Restaurant

DATA = Path(__file__).resolve().parents[2] / "data"


def existing_count(db, model, rows) -> int:
    count = 0
    ids = [row["id"] for row in rows]
    for start in range(0, len(ids), 500):
        batch = ids[start:start + 500]
        count += len(db.scalars(select(model.id).where(model.id.in_(batch))).all())
    return count


def insert_missing_statement(model, rows):
    return (insert(model).values(rows)
            .on_conflict_do_nothing(index_elements=["id"])
            .returning(model.id))


def insert_missing(db, model, rows) -> int:
    result = db.execute(insert_missing_statement(model, rows))
    return len(result.scalars().all())


def load_catalog():
    restaurants = json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
    return restaurants, dishes


def plan(db, restaurants, dishes) -> tuple[int, int, int, int]:
    restaurant_existing = existing_count(db, Restaurant, restaurants)
    dish_existing = existing_count(db, Dish, dishes)
    return (len(restaurants) - restaurant_existing, restaurant_existing,
            len(dishes) - dish_existing, dish_existing)


def seed() -> tuple[int, int]:
    restaurants, dishes = load_catalog()
    with new_session() as db:  # one transaction: all or nothing
        inserted_restaurants = insert_missing(db, Restaurant, restaurants)
        inserted_dishes = 0
        for start in range(0, len(dishes), 500):
            inserted_dishes += insert_missing(db, Dish, dishes[start:start + 500])
        db.commit()
    return inserted_restaurants, inserted_dishes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="show inserts/skips without writing")
    args = parser.parse_args()
    if args.plan:
        restaurant_rows, dish_rows = load_catalog()
        with new_session() as db:
            r_insert, r_skip, d_insert, d_skip = plan(db, restaurant_rows, dish_rows)
        print(f"Plan: restaurants insert={r_insert}, skip_existing={r_skip}; "
              f"dishes insert={d_insert}, skip_existing={d_skip}; updates=0")
    else:
        restaurants_inserted, dishes_inserted = seed()
        print(f"Inserted {restaurants_inserted} restaurants and {dishes_inserted} dishes; updates=0")
