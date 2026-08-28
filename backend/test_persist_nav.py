import importlib
from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

SH = ZoneInfo("Asia/Shanghai")
# Aug 2026: 21=Fri 22=Sat 23=Sun 24=Mon 25=Tue 26=Wed 27=Thu 28=Fri
# 2026-04-03 = Good Friday (NYSE closed); 04-02 Thu, 04-04 Sat


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    import database
    importlib.reload(database)
    database.init_db()
    return database


def test_target_after_cutoff_is_prev_trading_day():
    import cache
    now = datetime(2026, 8, 27, 7, 0, tzinfo=SH)   # Thu 07:00
    assert cache._target_nav_date(now) == date(2026, 8, 26)   # Wed


def test_target_before_cutoff_steps_back_one_more():
    import cache
    now = datetime(2026, 8, 27, 5, 0, tzinfo=SH)   # Thu 05:00, pre-cutoff
    assert cache._target_nav_date(now) == date(2026, 8, 25)   # Tue


def test_target_on_monday_walks_back_to_friday():
    import cache
    now = datetime(2026, 8, 24, 7, 0, tzinfo=SH)   # Mon -> Sun/Sat skipped
    assert cache._target_nav_date(now) == date(2026, 8, 21)   # Fri


def test_target_skips_us_holiday():
    import cache
    now = datetime(2026, 4, 4, 7, 0, tzinfo=SH)    # Sat after Good Friday
    assert cache._target_nav_date(now) == date(2026, 4, 2)    # Thu (skips Fri holiday)


def test_persist_writes_target_row_once(db):
    import cache
    snap = SimpleNamespace(total_value_cny=300000.0, usdcnh_rate=7.5)
    cache._persist_nav(snap, now=datetime(2026, 8, 27, 7, 0, tzinfo=SH))
    rows = db.get_nav_history()
    assert [r.d for r in rows] == [date(2026, 8, 26)]
    assert rows[0].nav_cny == 300000.0
    assert rows[0].nav_usd == pytest.approx(40000.0)
    assert rows[0].source == "snapshot"


def test_persist_does_not_overwrite_existing_day(db):
    db.upsert_nav(date(2026, 8, 26), 1.0, 111.0, 7.0, "flex")
    import cache
    snap = SimpleNamespace(total_value_cny=999999.0, usdcnh_rate=7.5)
    cache._persist_nav(snap, now=datetime(2026, 8, 27, 7, 0, tzinfo=SH))
    row = db.get_nav_history()[0]
    assert row.nav_cny == 111.0 and row.source == "flex"


def test_persist_on_monday_writes_friday(db):
    import cache
    snap = SimpleNamespace(total_value_cny=300000.0, usdcnh_rate=7.5)
    cache._persist_nav(snap, now=datetime(2026, 8, 24, 7, 0, tzinfo=SH))  # Mon
    assert [r.d for r in db.get_nav_history()] == [date(2026, 8, 21)]     # Fri


def test_persist_skips_bad_nav(db):
    import cache
    cache._persist_nav(SimpleNamespace(total_value_cny=0.0, usdcnh_rate=7.5),
                       now=datetime(2026, 8, 27, 7, 0, tzinfo=SH))
    assert db.get_nav_history() == []


def test_persist_swallows_errors(db):
    import cache
    cache._persist_nav(None, now=datetime(2026, 8, 27, 7, 0, tzinfo=SH))  # AttributeError inside
