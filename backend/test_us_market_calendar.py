from datetime import date

from us_market_calendar import is_trading_day


def test_normal_weekday_is_trading_day():
    assert is_trading_day(date(2026, 8, 25))     # Tuesday, no holiday


def test_weekend_is_not_trading_day():
    assert not is_trading_day(date(2026, 8, 22))  # Sat
    assert not is_trading_day(date(2026, 8, 23))  # Sun


def test_new_year_is_holiday():
    assert not is_trading_day(date(2026, 1, 1))


def test_good_friday_is_holiday():
    assert not is_trading_day(date(2026, 4, 3))
    assert not is_trading_day(date(2027, 3, 26))


def test_thanksgiving_is_holiday():
    assert not is_trading_day(date(2026, 11, 26))


def test_independence_day_observed_friday():
    # 2026-07-04 is Saturday -> NYSE closed Friday 07-03
    assert not is_trading_day(date(2026, 7, 3))


def test_half_day_after_thanksgiving_still_trades():
    assert is_trading_day(date(2026, 11, 27))     # Friday, half day but open
