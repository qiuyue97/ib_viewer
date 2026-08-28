import asyncio
import importlib
from datetime import date

import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    import database
    importlib.reload(database)
    return database


def test_nearest_rate_exact_and_fallback():
    import scripts.backfill_nav as bf
    importlib.reload(bf)
    rates = {date(2026, 4, 13): 7.10, date(2026, 4, 15): 7.20}
    assert bf._nearest_rate(rates, date(2026, 4, 13)) == 7.10
    assert bf._nearest_rate(rates, date(2026, 4, 14)) == 7.10   # 最近的更早交易日
    assert bf._nearest_rate(rates, date(2026, 4, 10)) == 7.10   # 比最早还早 -> 用最早
    assert bf._nearest_rate({}, date(2026, 4, 13)) == 0.0


def test_backfill_writes_rows(db, monkeypatch):
    import scripts.backfill_nav as bf
    importlib.reload(bf)

    monkeypatch.setattr(
        bf, "fetch_nav_history",
        lambda: [(date(2026, 4, 13), 14000.0), (date(2026, 4, 20), 15400.0)],
    )

    async def fake_rates(start, end):
        return {date(2026, 4, 13): 7.14, date(2026, 4, 20): 7.14}

    monkeypatch.setattr(bf, "_usdcnh_by_date", fake_rates)

    asyncio.run(bf.main())

    rows = db.get_nav_history()
    assert [r.d for r in rows] == [date(2026, 4, 13), date(2026, 4, 20)]
    assert rows[0].nav_cny == pytest.approx(14000.0 * 7.14)
    assert rows[0].source == "flex"
