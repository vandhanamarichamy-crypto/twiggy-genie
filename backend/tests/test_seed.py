"""
Unit and CLI tests for `app.services.seed` including the safe `--if-empty` flag.

All tests run strictly against temporary isolated SQLite databases and NEVER
touch `backend/twiggy_genie.db`.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, delete, event, func, select
from sqlalchemy.orm import sessionmaker

from app.models import Dish, Restaurant
from app.services.seed import (
    EXPECTED_DISH_COUNT,
    EXPECTED_RESTAURANT_COUNT,
    run_seed,
)


def _make_temp_db(tmp_path: Path, name: str):
    db_file = tmp_path / name
    db_url = f"sqlite:///{db_file.as_posix()}"
    eng = create_engine(db_url, connect_args={"check_same_thread": False}, future=True)

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_conn, _rec):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    sf = sessionmaker(bind=eng, autocommit=False, autoflush=False, expire_on_commit=False)
    return db_url, eng, sf


def test_seed_if_empty_populates_empty_db_then_skips_when_complete(tmp_path: Path) -> None:
    _url, eng, sf = _make_temp_db(tmp_path, "seed_opt.db")
    try:
        # 1. Empty DB -> MUST seed all 120 restaurants & 3,000 dishes
        first = run_seed(target_engine=eng, session_factory=sf, if_empty=True)
        assert first.skipped is False
        assert first.restaurants_inserted == EXPECTED_RESTAURANT_COUNT
        assert first.dishes_inserted == EXPECTED_DISH_COUNT
        assert first.total_restaurants_in_db == EXPECTED_RESTAURANT_COUNT
        assert first.total_dishes_in_db == EXPECTED_DISH_COUNT

        # 2. Complete DB (120 / 3,000) -> MUST skip cleanly
        second = run_seed(target_engine=eng, session_factory=sf, if_empty=True)
        assert second.skipped is True
        assert second.restaurants_inserted == 0
        assert second.dishes_inserted == 0
        assert second.total_restaurants_in_db == EXPECTED_RESTAURANT_COUNT
        assert second.total_dishes_in_db == EXPECTED_DISH_COUNT

        # 3. Full idempotent run (if_empty=False) -> 0 duplicates, 0 inserts, 0 updates
        rerun = run_seed(target_engine=eng, session_factory=sf, if_empty=False)
        assert rerun.skipped is False
        assert rerun.restaurants_inserted == 0
        assert rerun.restaurants_updated == 0
        assert rerun.dishes_inserted == 0
        assert rerun.dishes_updated == 0
        assert rerun.total_restaurants_in_db == EXPECTED_RESTAURANT_COUNT
        assert rerun.total_dishes_in_db == EXPECTED_DISH_COUNT
    finally:
        eng.dispose()


def test_seed_if_empty_repairs_incomplete_db_without_duplicates(tmp_path: Path) -> None:
    _url, eng, sf = _make_temp_db(tmp_path, "seed_incomplete.db")
    try:
        run_seed(target_engine=eng, session_factory=sf, if_empty=True)

        # Case A: Remove 1 dish (120 restaurants, 2,999 dishes)
        with sf() as db:
            db.execute(delete(Dish).where(Dish.id == "D0001"))
            db.commit()

        repaired_dish = run_seed(target_engine=eng, session_factory=sf, if_empty=True)
        assert repaired_dish.skipped is False
        assert repaired_dish.restaurants_inserted == 0
        assert repaired_dish.dishes_inserted == 1
        assert repaired_dish.total_restaurants_in_db == EXPECTED_RESTAURANT_COUNT
        assert repaired_dish.total_dishes_in_db == EXPECTED_DISH_COUNT

        # Case B: Remove 1 restaurant (cascades its 25 dishes -> 119 / 2,975)
        with sf() as db:
            db.execute(delete(Restaurant).where(Restaurant.id == "R001"))
            db.commit()

        repaired_rest = run_seed(target_engine=eng, session_factory=sf, if_empty=True)
        assert repaired_rest.skipped is False
        assert repaired_rest.restaurants_inserted == 1
        assert repaired_rest.dishes_inserted == 25
        assert repaired_rest.total_restaurants_in_db == EXPECTED_RESTAURANT_COUNT
        assert repaired_rest.total_dishes_in_db == EXPECTED_DISH_COUNT

        with sf() as db:
            assert db.scalar(select(func.count(Restaurant.id))) == EXPECTED_RESTAURANT_COUNT
            assert db.scalar(select(func.count(Dish.id))) == EXPECTED_DISH_COUNT
    finally:
        eng.dispose()


def test_seed_cli_if_empty_flag_works_in_subprocess(tmp_path: Path) -> None:
    db_url, eng, _sf = _make_temp_db(tmp_path, "seed_cli.db")
    eng.dispose()

    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url

    p1 = subprocess.run(
        [sys.executable, "-m", "app.services.seed", "--if-empty"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "inserted: 120" in p1.stdout
    assert "inserted: 3000" in p1.stdout

    p2 = subprocess.run(
        [sys.executable, "-m", "app.services.seed", "--if-empty"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Seed skipped (--if-empty)" in p2.stdout
