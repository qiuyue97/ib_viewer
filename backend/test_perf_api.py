import importlib
from datetime import date

import pytest


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    import database
    importlib.reload(database)
    database.init_db()
    database.add_injection(100000.0, date(2026, 4, 13), "d1")
    database.upsert_nav(date(2026, 4, 13), 14000.0, 100000.0, 7.142857, "flex")
    database.upsert_nav(date(2026, 4, 20), 15400.0, 110000.0, 7.142857, "flex")
    import routers.performance as perf
    importlib.reload(perf)            # 让 perf 重新绑定到新 engine 的 DB 函数
    return perf


def test_performance_cny(seeded):
    r = seeded.performance("cny")
    assert r.currency == "cny"
    assert r.series[-1].ret_pct == 10.0          # (110000-100000)/100000
    assert r.summary.net_contributed == 100000.0
    assert r.summary.cumulative_return_pct == 10.0


def test_performance_usd(seeded):
    r = seeded.performance("usd")
    assert r.currency == "usd"
    assert r.series[0].ret_pct == 0.0


def test_performance_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "e.db"))
    import database
    importlib.reload(database)
    database.init_db()
    import routers.performance as perf
    importlib.reload(perf)
    r = perf.performance("cny")
    assert r.series == []
    assert r.summary is None
