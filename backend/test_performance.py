from datetime import date

from performance import _resolve_cashflows, compute_performance, NavRow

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


def _nr(y, m, d, nav_usd, nav_cny, rate):
    return NavRow(date(y, m, d), nav_usd, nav_cny, rate)


def test_empty_nav_returns_empty():
    r = compute_performance([], [(date(2026, 4, 10), 100000.0)], "cny")
    assert r.series == []
    assert r.summary is None


def test_flat_nav_index_stays_100():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.142857),
            _nr(2026, 4, 14, 14000, 100000, 7.142857)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "cny")
    assert r.series[-1].twr_index == 100.0
    assert r.series[-1].pnl == 0.0


def test_ten_percent_gain():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.14),
            _nr(2026, 4, 20, 15400, 110000, 7.14)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "cny")
    assert r.series[-1].twr_index == 110.0
    assert r.series[-1].pnl == 10000.0
    assert r.summary.cumulative_twr_pct == 10.0


def test_fx_loss_shows_on_first_day():
    rows = [_nr(2026, 4, 13, 14000, 99700, 7.121428)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "cny")
    assert r.series[-1].twr_index == 99.7
    assert r.series[-1].pnl == -300.0


def test_transfer_gap_flat_then_drop():
    rows = [_nr(2026, 4, 13, 14000, 99700, 7.121428)]
    r = compute_performance(rows, [(date(2026, 4, 10), 100000.0)], "cny")
    assert [p.d for p in r.series[:3]] == [
        date(2026, 4, 10), date(2026, 4, 11), date(2026, 4, 12),
    ]
    assert all(p.twr_index == 100.0 and p.net_contributed == 0.0 for p in r.series[:3])
    assert r.series[-1].d == date(2026, 4, 13)
    assert r.series[-1].twr_index == 99.7
    assert r.summary.first_injection_date == date(2026, 4, 10)
    assert r.summary.first_effective_date == date(2026, 4, 13)


def test_multi_injection_chain_unaffected_by_second_deposit():
    rows = [
        _nr(2026, 4, 13, 14000, 100000, 7.14),
        _nr(2026, 4, 20, 14700, 105000, 7.14),   # +5%
        _nr(2026, 4, 30, 44700, 305000, 7.14),   # 2nd deposit 200k lands -> r=0
        _nr(2026, 5, 5, 43359, 295850, 7.14),    # -3%
    ]
    inj = [(date(2026, 4, 13), 100000.0), (date(2026, 4, 30), 200000.0)]
    r = compute_performance(rows, inj, "cny")
    assert r.series[-1].twr_index == round(100 * 1.05 * 0.97, 4)
    assert r.series[-1].net_contributed == 300000.0


def test_pending_injection_not_in_series():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.14)]
    inj = [(date(2026, 4, 13), 100000.0), (date(2026, 5, 1), 50000.0)]
    r = compute_performance(rows, inj, "cny")
    assert r.series[-1].net_contributed == 100000.0
    assert r.summary.pending_contributed == 50000.0


def test_withdrawal_reduces_net_contributed():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.14),
            _nr(2026, 4, 20, 7000, 50000, 7.14)]
    inj = [(date(2026, 4, 13), 100000.0), (date(2026, 4, 20), -50000.0)]
    r = compute_performance(rows, inj, "cny")
    assert r.series[-1].net_contributed == 50000.0
    assert r.series[-1].twr_index == 100.0


def test_usd_currency_path():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.142857),
            _nr(2026, 4, 20, 15000, 108000, 7.2)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "usd")
    assert r.series[0].twr_index == 100.0
    assert r.series[-1].twr_index == round(100 * 15000 / 14000, 4)
