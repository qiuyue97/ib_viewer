import importlib
from types import SimpleNamespace

import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    import database
    importlib.reload(database)
    database.init_db()
    return database


def test_persist_nav_writes_today_row(db):
    import cache
    snap = SimpleNamespace(total_value_cny=300000.0, usdcnh_rate=7.5)
    cache._persist_nav(snap)
    rows = db.get_nav_history()
    assert len(rows) == 1
    assert rows[0].nav_cny == 300000.0
    assert rows[0].nav_usd == pytest.approx(40000.0)
    assert rows[0].source == "snapshot"


def test_persist_nav_swallows_errors(db):
    import cache
    cache._persist_nav(None)   # 内部 AttributeError —— 必须不抛
