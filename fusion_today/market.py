"""Market data from Elexon and NESO: fetch functions return the raw payload, parse functions type it."""
from collections import defaultdict
from datetime import date, datetime, timedelta

import httpx
from pydantic import BaseModel, TypeAdapter

from fusion_today.periods import day_start_utc, period_starts

ELEXON = "https://data.elexon.co.uk/bmrs/api/v1"
NESO = "https://api.neso.energy/api/3/action/datastore_search"
NESO_DAILY_DEMAND = "177f6fa4-ae49-4182-81ea-0c6b35f26ca6"  # "Demand Data Update": the last few weeks


class IncompleteDay(Exception):
    """A source has not published every settlement period yet."""


# ── Fetch ────────────────────────────────────────────────────────────────────

def _get(client: httpx.Client, url: str, **params) -> dict | list:
    response = client.get(url, params=params)
    response.raise_for_status()
    return response.json()


def fetch_market_index(client: httpx.Client, day: date) -> list[dict]:
    """Half-hourly wholesale price (Market Index Data). The API filters by UTC time, so trim to the day."""
    start, end = day_start_utc(day), day_start_utc(day + timedelta(days=1))
    rows = _get(client, f"{ELEXON}/balancing/pricing/market-index", format="json",
                **{"from": f"{start:%Y-%m-%dT%H:%MZ}", "to": f"{end:%Y-%m-%dT%H:%MZ}"})["data"]
    return [r for r in rows if r["settlementDate"] == day.isoformat()]


def fetch_system_prices(client: httpx.Client, day: date) -> list[dict]:
    """Imbalance ("system") price and net imbalance volume."""
    return _get(client, f"{ELEXON}/balancing/settlement/system-prices/{day}", format="json")["data"]


def fetch_generation(client: httpx.Client, day: date) -> list[dict]:
    """Transmission-metered output by fuel, and interconnector flows (positive is import)."""
    return _get(client, f"{ELEXON}/datasets/FUELHH", settlementDateFrom=str(day), settlementDateTo=str(day),
                format="json")["data"]


def fetch_wind_turned_down(client: httpx.Client, day: date) -> list[dict]:
    """Accepted bids of wind farms. The full response is about 15 MB a day, so only wind rows are kept.

    The volumes come under four data types; "Tagged" is the one whose sum over all units equals the total
    accepted bid volume in the system price data.
    """
    units = _get(client, f"{ELEXON}/reference/bmunits/all")
    wind = {u["elexonBmUnit"] for u in units if u["fuelType"] == "WIND"}
    rows = _get(client, f"{ELEXON}/balancing/settlement/indicative/volumes/all/bid/{day}", format="json")["data"]
    return [{k: r[k] for k in ("settlementPeriod", "bmUnit", "totalVolumeAccepted")}
            for r in rows if r["dataType"] == "Tagged" and r["bmUnit"] in wind and r["totalVolumeAccepted"]]


def fetch_neso_demand(client: httpx.Client, day: date) -> list[dict]:
    """National demand and the small-scale wind and solar that Elexon's meters do not see."""
    return _get(client, NESO, resource_id=NESO_DAILY_DEMAND, limit=100,
                filters=f'{{"SETTLEMENT_DATE":"{day}"}}')["result"]["records"]


# ── Parse ────────────────────────────────────────────────────────────────────

class _Index(BaseModel):
    settlementPeriod: int
    price: float
    volume: float


class _System(BaseModel):
    settlementPeriod: int
    systemSellPrice: float
    netImbalanceVolume: float


class _Fuel(BaseModel):
    settlementPeriod: int
    fuelType: str
    generation: float


class _Bid(BaseModel):
    settlementPeriod: int
    totalVolumeAccepted: float


class _Neso(BaseModel):
    SETTLEMENT_PERIOD: int
    FORECAST_ACTUAL_INDICATOR: str
    ND: float
    EMBEDDED_WIND_GENERATION: float
    EMBEDDED_SOLAR_GENERATION: float


class HalfHour(BaseModel):
    """One settlement period of the day. Power is in MW, energy in MWh, prices in GBP/MWh."""

    period: int
    start_utc: datetime
    market_price: float
    system_price: float
    imbalance_mwh: float
    generation_mw: dict[str, float]
    wind_turned_down_mw: float | None = None
    national_demand_mw: float | None = None
    embedded_wind_mw: float | None = None
    embedded_solar_mw: float | None = None


def _require_all(name: str, found, day: date) -> None:
    missing = sorted(set(range(1, len(period_starts(day)) + 1)) - set(found))
    if missing:
        raise IncompleteDay(f"{name} has no data for settlement periods {missing} of {day}")


def parse_day(day: date, raw: dict[str, list[dict]]) -> list[HalfHour]:
    """Join the raw payloads into one row per settlement period.

    Prices and generation must cover the whole day (``IncompleteDay`` otherwise). ``wind_turned_down`` and
    ``neso_demand`` are context: absent or forecast values are left as None.
    """
    # Providers report a price of zero when nothing traded, so weight by volume and skip empty rows.
    traded: dict[int, list[_Index]] = defaultdict(list)
    for row in TypeAdapter(list[_Index]).validate_python(raw["market_index"]):
        if row.volume > 0:
            traded[row.settlementPeriod].append(row)
    _require_all("Market index price", traded, day)

    system = {r.settlementPeriod: r for r in TypeAdapter(list[_System]).validate_python(raw["system_prices"])}
    _require_all("System price", system, day)

    fuel: dict[int, dict[str, float]] = defaultdict(dict)
    for row in TypeAdapter(list[_Fuel]).validate_python(raw["generation"]):
        fuel[row.settlementPeriod][row.fuelType] = row.generation
    _require_all("Generation by fuel", fuel, day)

    turned_down = None
    if "wind_turned_down" in raw:
        turned_down = defaultdict(float)
        for row in TypeAdapter(list[_Bid]).validate_python(raw["wind_turned_down"]):
            turned_down[row.settlementPeriod] -= row.totalVolumeAccepted * 2  # MWh in a half-hour to MW

    neso = {r.SETTLEMENT_PERIOD: r for r in TypeAdapter(list[_Neso]).validate_python(raw.get("neso_demand", []))
            if r.FORECAST_ACTUAL_INDICATOR == "A"}

    rows = []
    for period, start in enumerate(period_starts(day), start=1):
        volume = sum(r.volume for r in traded[period])
        n = neso.get(period)
        rows.append(HalfHour(
            period=period, start_utc=start,
            market_price=sum(r.price * r.volume for r in traded[period]) / volume,
            system_price=system[period].systemSellPrice, imbalance_mwh=system[period].netImbalanceVolume,
            generation_mw=fuel[period],
            wind_turned_down_mw=None if turned_down is None else turned_down[period],
            national_demand_mw=n and n.ND, embedded_wind_mw=n and n.EMBEDDED_WIND_GENERATION,
            embedded_solar_mw=n and n.EMBEDDED_SOLAR_GENERATION))
    return rows
