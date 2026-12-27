"""Idempotent database seeder preserving exact IDs (R001–R120, D0001–D3000).

Run from the project root:
    .venv/bin/python -m backend.scripts.seed
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import settings
from backend.app.database.db import SessionLocal, engine, init_db
from backend.app.database.models import Dish, Restaurant
from backend.app.database.schemas import DishRecord, RestaurantRecord
from backend.app.utils.dish_images import resolve_dish_image_url


def load_json(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def seed_database(
    session: Session | None = None,
    target_engine: Engine | None = None,
    data_dir: Path | None = None,
) -> dict:
    """Validate and upsert all restaurants and dishes idempotently."""
    resolved_dir = data_dir or settings.data_dir
    resolved_engine = target_engine or engine
    init_db(resolved_engine)

    raw_restaurants = load_json(resolved_dir / "restaurants.json")
    raw_dishes = load_json(resolved_dir / "dishes.json")

    validated_restaurants = [RestaurantRecord.model_validate(row) for row in raw_restaurants]
    validated_dishes = [DishRecord.model_validate(row) for row in raw_dishes]

    owns_session = session is None
    db = session or sessionmaker(bind=resolved_engine, autoflush=False, autocommit=False)()

    try:
        for r in validated_restaurants:
            db.merge(
                Restaurant(
                    id=r.id,
                    name=r.name,
                    city=r.city,
                    cuisine=r.cuisine,
                    description=r.description,
                    lat=r.lat,
                    lng=r.lng,
                    rating=r.rating,
                    open_hours=r.open_hours,
                    is_open=r.is_open,
                    price_band=r.price_band,
                )
            )
        db.flush()

        for d in validated_dishes:
            db.merge(
                Dish(
                    id=d.id,
                    restaurant_id=d.restaurant_id,
                    name=d.name,
                    veg_type=d.veg_type,
                    jain_friendly=d.jain_friendly,
                    spice_level=d.spice_level,
                    allergens=d.allergens,
                    price=d.price,
                    prep_minutes=d.prep_minutes,
                    rating=d.rating,
                    image_url=resolve_dish_image_url(d.name),
                )
            )

        db.commit()
        return verify_seed_counts(db)
    except Exception:
        db.rollback()
        raise
    finally:
        if owns_session:
            db.close()


def verify_seed_counts(db: Session) -> dict:
    """Compute key dataset sanity metrics straight from the database."""
    restaurant_count = db.scalar(select(func.count()).select_from(Restaurant)) or 0
    dish_count = db.scalar(select(func.count()).select_from(Dish)) or 0
    closed_count = (
        db.scalar(select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(False)))
        or 0
    )
    late_night_count = (
        db.scalar(
            select(func.count()).select_from(Restaurant).where(Restaurant.open_hours == "18:00-02:00")
        )
        or 0
    )
    spice_zero_count = (
        db.scalar(select(func.count()).select_from(Dish).where(Dish.spice_level == 0)) or 0
    )
    nonveg_dishes = db.scalars(select(Dish).where(Dish.veg_type == "nonveg")).all()
    nonveg_egg_trap_count = sum(1 for d in nonveg_dishes if "egg" in (d.allergens or []))

    r001 = db.get(Restaurant, "R001")
    d0001 = db.get(Dish, "D0001")

    return {
        "restaurants": restaurant_count,
        "dishes": dish_count,
        "closed_restaurants": closed_count,
        "late_night_restaurants": late_night_count,
        "spice_level_zero_dishes": spice_zero_count,
        "nonveg_egg_allergen_traps": nonveg_egg_trap_count,
        "spot_check_R001": r001.name if r001 else None,
        "spot_check_D0001": d0001.name if d0001 else None,
    }


def main() -> None:
    db = SessionLocal()
    try:
        stats = seed_database(session=db, target_engine=engine)
    finally:
        db.close()

    print("Seed complete — verification summary:")
    for key, value in stats.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
