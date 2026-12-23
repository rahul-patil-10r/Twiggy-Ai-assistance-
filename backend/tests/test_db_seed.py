"""Phase 2 tests: schema constraints, idempotent seeding, and Pydantic normalization."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.database.db import init_db
from backend.app.database.models import (
    Cart,
    CartItem,
    ChatMessage,
    ChatSession,
    Dish,
    Order,
    OrderConfirmation,
    OrderStatusEnum,
    Restaurant,
    User,
    UserProfile,
)
from backend.app.database.schemas import (
    DishRecord,
    EvalTokenRequest,
    is_dish_allowed_for_diet,
    normalize_allergens,
    normalize_city,
)
from backend.scripts.seed import seed_database


@pytest.fixture()
def temp_db(tmp_path: Path):
    db_file = tmp_path / "test_twiggy.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(test_engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    init_db(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    session = TestSession()
    try:
        yield test_engine, session
    finally:
        session.close()
        test_engine.dispose()


def test_seed_is_idempotent_and_matches_dataset_counts(temp_db):
    test_engine, session = temp_db

    first = seed_database(session=session, target_engine=test_engine)
    second = seed_database(session=session, target_engine=test_engine)

    assert first == second
    assert first["restaurants"] == 120
    assert first["dishes"] == 3000
    assert first["closed_restaurants"] == 9
    assert first["late_night_restaurants"] == 12
    assert first["spice_level_zero_dishes"] == 430
    assert first["nonveg_egg_allergen_traps"] == 62
    assert first["spot_check_R001"] == "Chaat Hub 1"
    assert first["spot_check_D0001"] == "Mysore Masala Dosa"


def test_duplicate_dish_names_allowed_and_keyed_by_dish_id(temp_db):
    test_engine, session = temp_db
    seed_database(session=session, target_engine=test_engine)

    # Confirm duplicate (restaurant_id, name) pairs exist in the seeded DB
    dup_pair = session.execute(
        select(Dish.restaurant_id, Dish.name, func.count(Dish.id))
        .group_by(Dish.restaurant_id, Dish.name)
        .having(func.count(Dish.id) > 1)
        .limit(1)
    ).first()
    assert dup_pair is not None
    rest_id, dish_name, _ = dup_pair

    dup_dishes = session.scalars(
        select(Dish).where(Dish.restaurant_id == rest_id, Dish.name == dish_name)
    ).all()
    assert len(dup_dishes) >= 2

    # Same user cart can hold two distinct dish_ids sharing the exact same dish name
    user = User(email="dup@test.local", is_eval_user=True)
    session.add(user)
    session.flush()
    session.add(
        UserProfile(
            user_id=user.id, city="Bengaluru", lat=12.97, lng=77.59, diet="nonveg", allergens=[]
        )
    )
    cart = Cart(user_id=user.id, restaurant_id=rest_id)
    session.add(cart)
    session.flush()
    session.add_all(
        [
            CartItem(cart_id=cart.id, dish_id=dup_dishes[0].id, quantity=1),
            CartItem(cart_id=cart.id, dish_id=dup_dishes[1].id, quantity=2),
        ]
    )
    session.commit()

    assert len(cart.items) == 2


def test_confirmation_id_unique_on_orders(temp_db):
    test_engine, session = temp_db
    seed_database(session=session, target_engine=test_engine)

    user = User(email="conf@test.local", is_eval_user=True)
    session.add(user)
    session.flush()

    conf = OrderConfirmation(
        confirmation_id="conf_single_use_1",
        user_id=user.id,
        restaurant_id="R001",
        cart_hash="a" * 64,
        total_amount=2500,
        requires_reconfirmation=True,
        reconfirmed=True,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    session.add(conf)
    session.flush()

    order1 = Order(
        user_id=user.id,
        restaurant_id="R001",
        confirmation_id=conf.confirmation_id,
        status=OrderStatusEnum.PLACED.value,
        total_amount=2500,
        eta_minutes=30,
        delivery_address="Indiranagar",
        delivery_lat=12.97,
        delivery_lng=77.64,
    )
    session.add(order1)
    session.commit()

    # Reusing the same confirmation_id must fail at the DB level
    order2 = Order(
        user_id=user.id,
        restaurant_id="R001",
        confirmation_id=conf.confirmation_id,
        status=OrderStatusEnum.PLACED.value,
        total_amount=2500,
        eta_minutes=30,
        delivery_address="Indiranagar",
        delivery_lat=12.97,
        delivery_lng=77.64,
    )
    session.add(order2)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_db_check_constraint_rejects_invalid_spice_level(temp_db):
    test_engine, session = temp_db
    seed_database(session=session, target_engine=test_engine)

    bad_dish = Dish(
        id="D9999",
        restaurant_id="R001",
        name="Invalid Spice",
        veg_type="veg",
        jain_friendly=False,
        spice_level=6,
        allergens=[],
        price=100,
        prep_minutes=10,
        rating=4.0,
    )
    session.add(bad_dish)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_chat_session_cascade_delete(temp_db):
    _engine, session = temp_db
    user = User(email="chat@test.local", is_eval_user=False)
    session.add(user)
    session.flush()
    chat = ChatSession(user_id=user.id, title="Lunch")
    session.add(chat)
    session.flush()
    session.add(
        ChatMessage(session_id=chat.id, role="user", content="Order biryani", tool_calls=[])
    )
    session.commit()

    session.delete(user)
    session.commit()
    assert session.scalar(select(func.count()).select_from(ChatMessage)) == 0


def test_pydantic_bounds_and_normalizers():
    # spice_level=0 must pass; spice_level=6 must fail
    ok = DishRecord(
        id="D0001",
        restaurant_id="R001",
        name="Mild Dish",
        veg_type="veg",
        jain_friendly=True,
        spice_level=0,
        allergens=["Peanuts", "Tree Nuts", "peanut"],
        price=200,
        prep_minutes=15,
        rating=4.2,
    )
    assert ok.allergens == ["peanut", "tree_nut"]

    with pytest.raises(ValidationError):
        DishRecord(
            id="D0002",
            restaurant_id="R001",
            name="Too Spicy",
            veg_type="veg",
            jain_friendly=False,
            spice_level=6,
            price=200,
            prep_minutes=15,
            rating=4.0,
        )

    req = EvalTokenRequest(diet="Jain", allergens=["peanuts", "soy"], city="Bangalore")
    assert req.diet == "jain"
    assert req.allergens == ["peanut", "soy"]
    assert req.city == "Bengaluru"
    assert req.budget is None

    assert normalize_allergens(["Groundnuts", "Milk", "egg"]) == ["peanut", "dairy", "egg"]
    assert normalize_city("bombay") == "Mumbai"

    assert is_dish_allowed_for_diet("veg", True, "jain") is True
    assert is_dish_allowed_for_diet("veg", False, "jain") is False
    assert is_dish_allowed_for_diet("egg", False, "veg") is False
    assert is_dish_allowed_for_diet("egg", False, "eggetarian") is True
    assert is_dish_allowed_for_diet("nonveg", False, "eggetarian") is False
    assert is_dish_allowed_for_diet("nonveg", False, "nonveg") is True
