import importlib
from datetime import date

import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    import database
    importlib.reload(database)
    return database


def test_backfill_writes_flex_rows(db, monkeypatch):
    import scripts.backfill_nav as bf
    importlib.reload(bf)

    monkeypatch.setattr(bf, "fetch_nav_history", lambda: [
        (date(2026, 4, 10), 14650.0, 6.826),
        (date(2026, 5, 1), 43966.0, 6.831),
    ])

    bf.main()

    rows = db.get_nav_history()
    assert [r.d for r in rows] == [date(2026, 4, 10), date(2026, 5, 1)]
    assert rows[0].nav_cny == pytest.approx(14650.0 * 6.826)
    assert rows[0].usdcnh == 6.826
    assert rows[0].source == "flex"


def test_backfill_empty_flex_is_noop(db, monkeypatch):
    import scripts.backfill_nav as bf
    importlib.reload(bf)
    monkeypatch.setattr(bf, "fetch_nav_history", lambda: [])
    bf.main()
    assert db.get_nav_history() == []


def test_backfill_from_xml_file(db, tmp_path):
    from test_flex_client import STATEMENT
    xml = tmp_path / "flex.xml"
    xml.write_text(STATEMENT, encoding="utf-8")

    import scripts.backfill_nav as bf
    importlib.reload(bf)
    bf.main(str(xml))

    rows = db.get_nav_history()
    assert [r.d for r in rows] == [date(2026, 4, 13)]   # STATEMENT: 去重+丢零后一行
    assert rows[0].usdcnh == 8.0                        # 1 / 0.125
    assert rows[0].source == "flex"
