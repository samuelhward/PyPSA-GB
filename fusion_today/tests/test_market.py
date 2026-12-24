from datetime import date, datetime, timezone

import pytest

from fusion_today.market import IncompleteDay, parse_day
from fusion_today.periods import period_starts


def payload(periods):
    return {
        "market_index": [{"settlementPeriod": p, "price": 50, "volume": 10} for p in periods]
        + [{"settlementPeriod": p, "price": 0, "volume": 0} for p in periods],
        "system_prices": [{"settlementPeriod": p, "systemSellPrice": 60, "netImbalanceVolume": -5} for p in periods],
        "generation": [{"settlementPeriod": p, "fuelType": "WIND", "generation": 9000} for p in periods],
    }


@pytest.mark.parametrize(("day", "count"), [
    (date(2026, 12, 23), 48), (date(2026, 3, 29), 46), (date(2026, 10, 25), 50)])
def test_clock_change_days(day, count):
    assert len(period_starts(day)) == count
    assert len(parse_day(day, payload(range(1, count + 1)))) == count


def test_summer_day_starts_at_2300_utc():
    assert period_starts(date(2026, 6, 14))[0] == datetime(2026, 6, 13, 23, tzinfo=timezone.utc)


def test_provider_with_no_trades_is_ignored():
    assert parse_day(date(2026, 12, 23), payload(range(1, 49)))[0].market_price == 50


@pytest.mark.parametrize("source", ["market_index", "system_prices", "generation"])
def test_missing_period_is_refused(source):
    raw = payload(range(1, 49))
    raw[source] = [r for r in raw[source] if r["settlementPeriod"] != 7]
    with pytest.raises(IncompleteDay, match=r"\[7\]"):
        parse_day(date(2026, 12, 23), raw)


def test_context_is_optional_and_forecasts_are_not_used():
    raw = payload(range(1, 49))
    raw["wind_turned_down"] = [{"settlementPeriod": 1, "totalVolumeAccepted": -100}]
    raw["neso_demand"] = [{"SETTLEMENT_PERIOD": p, "FORECAST_ACTUAL_INDICATOR": flag, "ND": 30000,
                           "EMBEDDED_WIND_GENERATION": 0, "EMBEDDED_SOLAR_GENERATION": 0}
                          for p, flag in [(1, "A"), (2, "F")]]
    first, second = parse_day(date(2026, 12, 23), raw)[:2]
    assert (first.wind_turned_down_mw, second.wind_turned_down_mw) == (200, 0)
    assert (first.national_demand_mw, first.embedded_solar_mw, second.national_demand_mw) == (30000, 0, None)
    assert parse_day(date(2026, 12, 23), payload(range(1, 49)))[0].wind_turned_down_mw is None
