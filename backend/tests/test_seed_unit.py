from sqlalchemy.dialects import postgresql

from app.models import Restaurant
from scripts.seed import insert_missing_statement


def test_catalog_seed_skips_existing_ids_without_updating_rows():
    row = {
        "id": "R001",
        "name": "Example",
        "city": "Bengaluru",
        "cuisine": "South Indian",
        "description": "Sample",
        "lat": 12.97,
        "lng": 77.59,
        "rating": 4.5,
        "open_hours": "09:00-22:00",
        "is_open": True,
        "price_band": 2,
    }
    statement = str(insert_missing_statement(Restaurant, [row]).compile(
        dialect=postgresql.dialect()))

    assert "ON CONFLICT (id) DO NOTHING" in statement
    assert "DO UPDATE" not in statement
    assert "RETURNING restaurants.id" in statement
