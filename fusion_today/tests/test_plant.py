import pytest

from fusion_today.plant import Plant, simulate_period, summarise

PLANT = Plant()  # 400 MW, GBP 12/MWh, bids at 10.80 and offers at 13.20


def run(market, system, imbalance):
    return simulate_period(1, market, system, imbalance, PLANT)


def test_sells_full_output_above_running_cost():
    r = run(100, 100, 0)
    assert (r.sold_mwh, r.generated_mwh, r.revenue_gbp, r.profit_gbp) == (200, 200, 20_000, 17_600)


def test_stays_off_below_running_cost():
    r = run(-5, 5, 0)
    assert (r.sold_mwh, r.generated_mwh, r.revenue_gbp, r.profit_gbp) == (0, 0, 0, 0)


def test_turned_down_when_long_and_cheap():
    """It keeps the market revenue, saves its fuel and pays back 10.80/MWh."""
    r = run(40, 1.3, -300)
    assert (r.turned_down_mwh, r.generated_mwh) == (200, 0)
    assert r.profit_gbp == pytest.approx(200 * (40 - 10.8))


@pytest.mark.parametrize(("system", "imbalance", "down"), [(1.3, -50, 50), (50, -300, 0), (1.3, 300, 0)])
def test_turn_down_needs_a_long_system_and_a_low_price(system, imbalance, down):
    assert run(40, system, imbalance).turned_down_mwh == down


def test_turned_up_from_idle_when_short():
    r = run(5, 80, 120)
    assert (r.sold_mwh, r.turned_up_mwh, r.generated_mwh) == (0, 120, 120)
    assert r.profit_gbp == pytest.approx(120 * 1.2)


def test_day_totals():
    prices = [100, 0]
    day = summarise([run(p, p, 0) for p in prices], prices, PLANT)
    assert (day.generated_mwh, day.capacity_factor, day.price_captured, day.price_average) == (200, 0.5, 100, 50)
    assert (day.periods_sold, day.periods) == (1, 2)


def test_day_with_no_sales_has_no_captured_price():
    assert summarise([run(0, 20, 0)], [0], PLANT).price_captured is None
