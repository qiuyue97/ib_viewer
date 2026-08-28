from datetime import date

from performance import _resolve_cashflows

NAV = [date(2026, 4, 13), date(2026, 4, 14), date(2026, 4, 30), date(2026, 5, 4)]


def test_exact_date_match():
    cf, pending = _resolve_cashflows([(date(2026, 4, 30), 200000.0)], NAV)
    assert cf == {date(2026, 4, 30): 200000.0}
    assert pending == 0.0


def test_shift_forward_to_next_nav_date():
    cf, pending = _resolve_cashflows([(date(2026, 4, 10), 100000.0)], NAV)
    assert cf == {date(2026, 4, 13): 100000.0}
    assert pending == 0.0


def test_injection_after_last_nav_is_pending():
    cf, pending = _resolve_cashflows([(date(2026, 6, 1), 50000.0)], NAV)
    assert cf == {}
    assert pending == 50000.0


def test_two_injections_same_effective_date():
    cf, _ = _resolve_cashflows(
        [(date(2026, 4, 11), 100000.0), (date(2026, 4, 12), 20000.0)], NAV
    )
    assert cf == {date(2026, 4, 13): 120000.0}


def test_withdrawal_negative_amount():
    cf, pending = _resolve_cashflows([(date(2026, 4, 14), -30000.0)], NAV)
    assert cf == {date(2026, 4, 14): -30000.0}
    assert pending == 0.0


def test_empty_nav_dates_all_pending():
    cf, pending = _resolve_cashflows([(date(2026, 4, 10), 100000.0)], [])
    assert cf == {}
    assert pending == 100000.0
