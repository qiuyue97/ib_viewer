from datetime import date

from performance import _resolve_cashflows, compute_performance, NavRow


def _rows(*triples):
    """triples: (y, m, d, nav_usd)。汇率固定 7.0，nav_cny = nav_usd * 7。"""
    return [NavRow(date(y, m, dd), nu, nu * 7.0, 7.0) for (y, m, dd, nu) in triples]


def test_first_deposit_arrival_is_first_nav_row():
    # parser 已丢弃 total<=0 行 -> 首个 nav 行就是到账日；跳变从 0 起
    rows = _rows((2026, 4, 10, 14286.0), (2026, 4, 13, 14280.0), (2026, 4, 20, 14295.0))
    cf, pending = _resolve_cashflows([(date(2026, 4, 10), 100000.0)], rows)
    assert cf == {date(2026, 4, 10): 100000.0}   # 14286 ≈ 100000/7
    assert pending == 0.0


def test_second_deposit_detected_at_actual_arrival_not_registered_date():
    rows = _rows(
        (2026, 4, 10, 14286.0),   # dep1 到账
        (2026, 4, 29, 14300.0),   # 平
        (2026, 4, 30, 14310.0),   # dep2 登记日 —— 但没有跳变
        (2026, 5, 1, 42900.0),    # +28590 ≈ 200000/7 -> 真实到账
        (2026, 5, 4, 42920.0),
    )
    inj = [(date(2026, 4, 10), 100000.0), (date(2026, 4, 30), 200000.0)]
    cf, pending = _resolve_cashflows(inj, rows)
    assert cf == {date(2026, 4, 10): 100000.0, date(2026, 5, 1): 200000.0}
    assert pending == 0.0


def test_deposit_not_yet_arrived_is_pending():
    rows = _rows((2026, 4, 10, 14286.0), (2026, 4, 20, 14300.0), (2026, 4, 25, 14310.0))
    inj = [(date(2026, 4, 10), 100000.0), (date(2026, 4, 24), 200000.0)]
    cf, pending = _resolve_cashflows(inj, rows)
    assert cf == {date(2026, 4, 10): 100000.0}
    assert pending == 200000.0     # 序列里没有 ≈200000/7 的跳变


def test_injection_after_all_nav_dates_is_pending():
    rows = _rows((2026, 4, 10, 14286.0), (2026, 4, 20, 14300.0))
    cf, pending = _resolve_cashflows([(date(2026, 6, 1), 50000.0)], rows)
    assert cf == {}
    assert pending == 50000.0


def test_withdrawal_detected_as_negative_jump():
    rows = _rows(
        (2026, 4, 10, 28572.0),   # 约 200000/7
        (2026, 4, 20, 28580.0),
        (2026, 4, 21, 14290.0),   # -14290 ≈ -100000/7 -> 出金到账
        (2026, 4, 24, 14295.0),
    )
    inj = [(date(2026, 4, 10), 200000.0), (date(2026, 4, 20), -100000.0)]
    cf, pending = _resolve_cashflows(inj, rows)
    assert cf[date(2026, 4, 10)] == 200000.0
    assert cf[date(2026, 4, 21)] == -100000.0
    assert pending == 0.0


def test_empty_nav_all_pending():
    cf, pending = _resolve_cashflows([(date(2026, 4, 10), 100000.0)], [])
    assert cf == {}
    assert pending == 100000.0


def _nr(y, m, d, nav_usd, nav_cny, rate):
    return NavRow(date(y, m, d), nav_usd, nav_cny, rate)


def test_empty_nav_returns_empty():
    r = compute_performance([], [(date(2026, 4, 10), 100000.0)], "cny")
    assert r.series == []
    assert r.summary is None


def test_flat_nav_zero_return():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.142857),
            _nr(2026, 4, 14, 14000, 100000, 7.142857)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "cny")
    assert r.series[-1].ret_pct == 0.0
    assert r.series[-1].pnl == 0.0


def test_ten_percent_gain():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.14),
            _nr(2026, 4, 20, 15400, 110000, 7.14)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "cny")
    assert r.series[-1].ret_pct == 10.0          # (110000-100000)/100000
    assert r.series[-1].pnl == 10000.0
    assert r.summary.cumulative_return_pct == 10.0


def test_return_matches_simple_formula_and_ties_to_pnl():
    # 曲线终点 == 盈亏 ÷ 累计投入，和页面"总收益"口径完全一致
    rows = [_nr(2026, 4, 13, 100000 / 7.0, 100000, 7.0),
            _nr(2026, 8, 28, 304071.76 / 6.72, 304071.76, 6.72)]
    inj = [(date(2026, 4, 13), 100000.0), (date(2026, 4, 30), 200000.0)]
    # 4-30 无 nav 行 + 8-28 的跳变含 dep2 -> dep2 生效日落在 8-28
    r = compute_performance(rows, inj, "cny")
    assert r.summary.net_contributed == 300000.0
    assert r.summary.pnl == 4071.76
    assert r.summary.cumulative_return_pct == round(4071.76 / 300000 * 100, 4)


def test_fx_loss_shows_as_small_negative_first_day():
    rows = [_nr(2026, 4, 13, 14000, 99700, 7.121428)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "cny")
    assert r.series[-1].pnl == -300.0
    assert r.series[-1].ret_pct == round(-300.0 / 100000 * 100, 4)   # -0.3


def test_transfer_gap_flat_prefix():
    rows = [_nr(2026, 4, 13, 14000, 99700, 7.121428)]
    r = compute_performance(rows, [(date(2026, 4, 10), 100000.0)], "cny")
    assert [p.d for p in r.series[:3]] == [
        date(2026, 4, 10), date(2026, 4, 11), date(2026, 4, 12),
    ]
    assert all(p.ret_pct == 0.0 and p.net_contributed == 0.0 for p in r.series[:3])
    assert r.series[-1].d == date(2026, 4, 13)
    assert r.summary.first_injection_date == date(2026, 4, 10)
    assert r.summary.first_effective_date == date(2026, 4, 13)


def test_no_step_on_second_deposit_day():
    # 固定分母 -> 入金当天收益率曲线不跳台阶（pnl 连续）
    rows = [
        _nr(2026, 4, 13, 100000 / 7.14, 100000, 7.14),
        _nr(2026, 4, 29, 100700 / 7.14, 100700, 7.14),   # +700 盈亏
        _nr(2026, 4, 30, 300700 / 7.14, 300700, 7.14),   # 2nd deposit 200k 落账，盈亏仍 +700
        _nr(2026, 5, 5, 300900 / 7.14, 300900, 7.14),
    ]
    inj = [(date(2026, 4, 13), 100000.0), (date(2026, 4, 30), 200000.0)]
    r = compute_performance(rows, inj, "cny")
    by_d = {str(p.d): p for p in r.series}
    assert by_d["2026-04-29"].pnl == 700.0
    assert by_d["2026-04-30"].pnl == 700.0          # 盈亏连续，无跳变
    # 收益率也连续：29 日和 30 日都用固定分母 300000
    assert by_d["2026-04-29"].ret_pct == round(700 / 300000 * 100, 4)
    assert by_d["2026-04-30"].ret_pct == round(700 / 300000 * 100, 4)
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
    assert r.series[-1].pnl == 0.0
    assert r.series[-1].ret_pct == 0.0


def test_usd_currency_path():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.142857),
            _nr(2026, 4, 20, 15000, 108000, 7.2)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "usd")
    # 入金折 USD = 100000 / 7.142857 = 14000
    assert r.series[0].ret_pct == 0.0
    assert r.series[-1].pnl == round(15000 - 14000, 2)
    assert r.series[-1].ret_pct == round(1000 / 14000 * 100, 4)
