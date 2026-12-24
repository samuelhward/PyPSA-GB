import json
from datetime import date, timedelta

import pytest

from fusion_today.webpage import WEB, build


def result(day: str, solar: float | None = 100.0) -> dict:
    half_hour = {
        "start_utc": f"{day}T00:00:00Z", "market_price": 50.0, "embedded_solar_mw": solar,
        "embedded_wind_mw": None if solar is None else 1000.0,
        "generation_mw": {"WIND": 9000.0, "CCGT": 3000.0, "OCGT": 10.0, "INTFR": 500.0, "INTNED": -700.0, "PS": -50.0},
        "fusion": {"sold_mwh": 200.0, "turned_down_mwh": 0.0, "turned_up_mwh": 0.0, "revenue_gbp": 10000.0},
    }
    return {"date": day, "plant": {"capacity_mw": 400, "marginal_cost": 12.0},
            "summary": {"profit_gbp": 7600.0, "capacity_factor": 1.0}, "half_hours": [half_hour] * 2,
            "weather": [{"site": "Hornsea"}], "attribution": ["Elexon line", "Contains Met Office data"]}


@pytest.fixture
def days(tmp_path):
    folder = tmp_path / "days"
    folder.mkdir()
    for back in range(10):
        day = (date(2027, 1, 20) - timedelta(days=back)).isoformat()
        (folder / f"{day}.json").write_text(json.dumps(result(day)))
    (folder / "2026-06-14.json").write_text(json.dumps(result("2026-06-14", solar=None)))
    return folder


def test_build_writes_a_complete_site(days, tmp_path):
    site = tmp_path / "site"
    build(days, site)
    index = json.loads((site / "data" / "index.json").read_text())
    assert index["latest"] == "2027-01-20"
    shown = [d["date"] for d in index["days"]]
    assert shown[0] == "2027-01-20" and shown[-2:] == ["2027-01-14", "2026-06-14"] and len(shown) == 8
    assert all((site / "data" / f"day-{d}.json").exists() for d in shown)
    assert (site / "index.html").exists() and (site / "data" / "weeks.json").exists()

    day = json.loads((site / "data" / "day-2027-01-20.json").read_text())
    assert day["mix_mw"]["Wind"] == 10000 and day["mix_mw"]["Gas"] == 3010 and day["mix_mw"]["Net imports"] == -200
    assert day["attribution"] == ["Elexon line"] and "weather" not in day
    old = json.loads((site / "data" / "day-2026-06-14.json").read_text())
    assert not old["small_scale_included"] and "Solar" not in old["mix_mw"]


def test_model_weeks_add_up():
    for week in json.loads((WEB / "data" / "weeks.json").read_text()):
        assert len(week["hours"]) == 168
        if not week["earnings_hold"]:
            assert not [key for key in week if "gbp" in key]  # no money shown for a week that failed the benchmark
            continue
        generated = sum(h["sold"] + h["up"] - h["down"] for h in week["hours"])
        assert week["profit_gbp"] == pytest.approx(week["revenue_gbp"] - 12 * generated)
        assert week["revenue_gbp"] == pytest.approx(sum(h["revenue"] for h in week["hours"]))
