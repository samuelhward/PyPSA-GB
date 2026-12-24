"""One day, end to end: fetch, store raw, type, simulate, store results, export."""
import json
import logging
from datetime import date
from pathlib import Path

import httpx
import psycopg

from fusion_today import market, store, weather
from fusion_today.plant import Plant, simulate_period, summarise

log = logging.getLogger(__name__)

REQUIRED = {"market_index": market.fetch_market_index, "system_prices": market.fetch_system_prices,
            "generation": market.fetch_generation}
CONTEXT = {"wind_turned_down": market.fetch_wind_turned_down, "neso_demand": market.fetch_neso_demand,
           "weather": weather.fetch_weather}
METHOD = "real half-hourly prices, plant too small to move them"


def fetch(client: httpx.Client, day: date) -> tuple[dict[str, list[dict]], list[str]]:
    """Every source for the day. A context source that fails becomes a note rather than an error."""
    raw = {name: get(client, day) for name, get in REQUIRED.items()}
    notes = []
    for name, get in CONTEXT.items():
        try:
            raw[name] = get(client, day)
            if not raw[name] and name != "wind_turned_down":
                notes.append(f"{name}: nothing published for {day}")
        except (httpx.HTTPError, LookupError, OSError) as error:
            notes.append(f"{name}: {error}")
    return raw, notes


def transform(connection: psycopg.Connection, day: date, raw: dict[str, list[dict]], plant: Plant) -> dict:
    """Build staging and marts for the day from raw payloads, and return the export document."""
    half_hours = market.parse_day(day, raw)
    results = [simulate_period(h.period, h.market_price, h.system_price, h.imbalance_mwh, plant)
               for h in half_hours]
    summary = summarise(results, [h.market_price for h in half_hours], plant)
    readings = [weather.WeatherReading.model_validate(r) for r in raw.get("weather", [])]

    store.replace_day(connection, "staging.half_hour", day, [h.model_dump() for h in half_hours])
    store.replace_day(connection, "staging.weather", day, [r.model_dump() for r in readings])
    store.replace_day(connection, "marts.fusion_half_hour", day, [r.model_dump() for r in results], plant.name)
    store.replace_day(connection, "marts.fusion_day", day,
                      [{"assumptions": plant.model_dump(), **summary.model_dump()}], plant.name)
    return {
        "date": day.isoformat(), "method": METHOD, "plant": plant.model_dump(), "summary": summary.model_dump(),
        "half_hours": [h.model_dump(mode="json") | {"fusion": r.model_dump(exclude={"period"})}
                       for h, r in zip(half_hours, results, strict=True)],
        "weather": [r.model_dump(mode="json") for r in readings],
        "attribution": [f"Contains BMRS data © Elexon Limited copyright and database right {day.year}",
                        "Supported by National Energy SO Open Data",
                        weather.ATTRIBUTION],
    }


def run_day(connection: psycopg.Connection, day: date, plant: Plant, out: Path | None = None,
            refetch: bool = True) -> bool:
    """Process one day and log the outcome. Returns False when the day could not be completed.

    With ``refetch=False`` the day is rebuilt from the raw data already stored.
    """
    notes: list[str] = []
    try:
        if refetch:
            with httpx.Client(timeout=90, follow_redirects=True,
                              transport=httpx.HTTPTransport(retries=3)) as client:
                raw, notes = fetch(client, day)
            store.save_raw(connection, day, raw)
            connection.commit()
        else:
            raw = store.load_raw(connection, day)
        document = transform(connection, day, raw, plant)
        store.log_run(connection, day, "ok", notes)
        connection.commit()
    except (market.IncompleteDay, httpx.HTTPError, KeyError, ValueError) as error:
        connection.rollback()
        store.log_run(connection, day, "failed", [*notes, f"{type(error).__name__}: {error}"])
        connection.commit()
        log.error("%s failed: %s", day, error)
        return False

    for note in notes:
        log.warning("%s %s", day, note)
    s = document["summary"]
    captured = "nothing" if s["price_captured"] is None else f"£{s['price_captured']:.2f}/MWh"
    log.info("%s: %.0f MWh, %.0f%% of full output, revenue £%s, £%s above running cost, sold at %s "
             "(day average £%.2f/MWh)", day, s["generated_mwh"], 100 * s["capacity_factor"],
             f"{s['revenue_gbp']:,.0f}", f"{s['profit_gbp']:,.0f}", captured, s["price_average"])
    if out:
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{day}.json").write_text(json.dumps(document, indent=1))
    return True
