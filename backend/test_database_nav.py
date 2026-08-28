import importlib
from datetime import date

import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    """database.py 在模块加载时读 DB_PATH 并建 engine，故 reload 即可换库。"""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    import database
    importlib.reload(database)
    database.init_db()
    return database


def test_upsert_inserts_new_row(db):
    db.upsert_nav(date(2026, 4, 13), 14000.0, 99700.0, 7.121428, "flex")
    rows = db.get_nav_history()
    assert len(rows) == 1
    assert rows[0].d == date(2026, 4, 13)
    assert rows[0].nav_cny == 99700.0
    assert rows[0].source == "flex"


def test_upsert_updates_same_day(db):
    db.upsert_nav(date(2026, 4, 13), 1.0, 1.0, 7.0, "snapshot")
    db.upsert_nav(date(2026, 4, 13), 2.0, 2.0, 7.1, "snapshot")
    rows = db.get_nav_history()
    assert len(rows) == 1
    assert rows[0].nav_cny == 2.0
    assert rows[0].usdcnh == 7.1


def test_snapshot_does_not_overwrite_flex(db):
    db.upsert_nav(date(2026, 4, 13), 10.0, 70.0, 7.0, "flex")
    db.upsert_nav(date(2026, 4, 13), 999.0, 999.0, 9.9, "snapshot")
    row = db.get_nav_history()[0]
    assert row.nav_cny == 70.0
    assert row.source == "flex"


def test_flex_may_overwrite_snapshot(db):
    db.upsert_nav(date(2026, 4, 13), 1.0, 1.0, 7.0, "snapshot")
    db.upsert_nav(date(2026, 4, 13), 10.0, 70.0, 7.0, "flex")
    row = db.get_nav_history()[0]
    assert row.nav_cny == 70.0
    assert row.source == "flex"


def test_get_nav_history_sorted(db):
    for m_d in [(4, 15), (4, 13), (4, 14)]:
        db.upsert_nav(date(2026, *m_d), 1.0, 1.0, 7.0, "flex")
    assert [r.d for r in db.get_nav_history()] == [
        date(2026, 4, 13), date(2026, 4, 14), date(2026, 4, 15),
    ]
