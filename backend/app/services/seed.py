"""
Idempotent database seed script for Twiggy Genie.

Loads the real competition dataset via `app.services.data_loader`:
- 120 restaurants (`dataset/restaurants.json`)
- 3,000 dishes (`dataset/dishes.json`)

Safe to run repeatedly: existing records are matched by their original ID
(`R001`..`R120`, `D0001`..`D3000`) and updated only if values changed,
so duplicates are never created.

Usage (from `backend/`):
    python -m app.services.seed
    python -m app.services.seed --if-empty   # fast cold-start check for Render/Neon
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database import SessionLocal, check_db_connection, engine, init_db
from app.models import Dish, Restaurant
from app.services.data_loader import load_dishes, load_restaurants

EXPECTED_RESTAURANT_COUNT = 120
EXPECTED_DISH_COUNT = 3000


@dataclass
class SeedSummary:
    restaurants_inserted: int = 0
    restaurants_updated: int = 0
    restaurants_unchanged: int = 0
    dishes_inserted: int = 0
    dishes_updated: int = 0
    dishes_unchanged: int = 0
    total_restaurants_in_db: int = 0
    total_dishes_in_db: int = 0
    skipped: bool = False


def _normalize_allergens(raw: Any) -> list[str] | None:
    """Preserve None as unknown; normalize list values to lowercase unique strings."""
    if raw is None:
        return None
    if isinstance(raw, list):
        return sorted({str(item).strip().lower() for item in raw if str(item).strip()})
    return None


def seed_database(db: Session) -> SeedSummary:
    """Upsert all restaurants and dishes inside a single DB transaction."""
    summary = SeedSummary()
    restaurants_data = load_restaurants()
    dishes_data = load_dishes()

    # Preload existing rows in bulk so seeding stays fast even on remote Neon DB.
    existing_restaurants = {
        r.id: r for r in db.scalars(select(Restaurant)).all()
    }

    for row in restaurants_data:
        rest_id = str(row["id"]).strip()
        fields = {
            "name": str(row["name"]).strip(),
            "city": str(row["city"]).strip(),
            "cuisine": str(row["cuisine"]).strip(),
            "description": str(row.get("description") or ""),
            "lat": float(row["lat"]),
            "lng": float(row["lng"]),
            "rating": float(row["rating"]),
            "open_hours": str(row["open_hours"]).strip(),
            "is_open": bool(row["is_open"]),
            "price_band": int(row["price_band"]),
        }

        existing = existing_restaurants.get(rest_id)
        if existing is None:
            new_rest = Restaurant(id=rest_id, **fields)
            db.add(new_rest)
            existing_restaurants[rest_id] = new_rest
            summary.restaurants_inserted += 1
        else:
            changed = False
            for key, value in fields.items():
                if getattr(existing, key) != value:
                    setattr(existing, key, value)
                    changed = True
            if changed:
                summary.restaurants_updated += 1
            else:
                summary.restaurants_unchanged += 1

    # Flush restaurants first so PostgreSQL/SQLite FK checks on dishes succeed.
    db.flush()

    existing_dishes = {d.id: d for d in db.scalars(select(Dish)).all()}

    for row in dishes_data:
        dish_id = str(row["id"]).strip()
        fields = {
            "restaurant_id": str(row["restaurant_id"]).strip(),
            "name": str(row["name"]).strip(),
            "veg_type": str(row["veg_type"]).strip().lower(),
            "jain_friendly": bool(row["jain_friendly"]),
            "spice_level": int(row["spice_level"]),
            "allergens": _normalize_allergens(row.get("allergens")),
            "price": float(row["price"]),
            "prep_minutes": int(row["prep_minutes"]),
            "rating": float(row["rating"]),
        }

        existing = existing_dishes.get(dish_id)
        if existing is None:
            new_dish = Dish(id=dish_id, **fields)
            db.add(new_dish)
            existing_dishes[dish_id] = new_dish
            summary.dishes_inserted += 1
        else:
            changed = False
            for key, value in fields.items():
                if getattr(existing, key) != value:
                    setattr(existing, key, value)
                    changed = True
            if changed:
                summary.dishes_updated += 1
            else:
                summary.dishes_unchanged += 1

    db.commit()

    summary.total_restaurants_in_db = int(
        db.scalar(select(func.count(Restaurant.id))) or 0
    )
    summary.total_dishes_in_db = int(db.scalar(select(func.count(Dish.id))) or 0)
    return summary


def run_seed(
    target_engine: Engine | None = None,
    session_factory: sessionmaker[Session] | None = None,
    *,
    if_empty: bool = False,
) -> SeedSummary:
    """
    Initialize tables and run the idempotent dataset seed.

    When `if_empty=True`, skips seeding ONLY if the database already contains
    the expected 120 restaurants and 3,000 dishes. If empty or incomplete,
    safely runs the full idempotent upsert to fill any missing records.
    """
    active_engine = target_engine or engine
    active_session_factory = session_factory or SessionLocal

    check_db_connection(active_engine)
    init_db(active_engine)

    with active_session_factory() as db:
        # Always guarantee the single public judge demo account exists idempotently.
        from app.services.auth import ensure_demo_user

        ensure_demo_user(db)

        if if_empty:
            r_count = int(db.scalar(select(func.count(Restaurant.id))) or 0)
            d_count = int(db.scalar(select(func.count(Dish.id))) or 0)
            if r_count == EXPECTED_RESTAURANT_COUNT and d_count == EXPECTED_DISH_COUNT:
                return SeedSummary(
                    total_restaurants_in_db=r_count,
                    total_dishes_in_db=d_count,
                    skipped=True,
                )
        return seed_database(db)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Seed Twiggy Genie dataset into the database.")
    parser.add_argument(
        "--if-empty",
        action="store_true",
        help=(
            f"Skip seeding if DB already has exactly {EXPECTED_RESTAURANT_COUNT} restaurants "
            f"and {EXPECTED_DISH_COUNT} dishes; otherwise safely seed missing data."
        ),
    )
    args = parser.parse_args(argv)

    print(f"Database backend: {settings.database_backend_label}")
    summary = run_seed(if_empty=args.if_empty)
    if summary.skipped:
        print(
            f"Seed skipped (--if-empty): DB already populated with "
            f"{summary.total_restaurants_in_db} restaurants and "
            f"{summary.total_dishes_in_db} dishes."
        )
        return

    print(
        f"Restaurants -> inserted: {summary.restaurants_inserted}, "
        f"updated: {summary.restaurants_updated}, "
        f"unchanged: {summary.restaurants_unchanged}, "
        f"total in DB: {summary.total_restaurants_in_db}"
    )
    print(
        f"Dishes      -> inserted: {summary.dishes_inserted}, "
        f"updated: {summary.dishes_updated}, "
        f"unchanged: {summary.dishes_unchanged}, "
        f"total in DB: {summary.total_dishes_in_db}"
    )


if __name__ == "__main__":
    main()
