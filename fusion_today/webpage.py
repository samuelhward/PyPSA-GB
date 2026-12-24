"""The results page: turns daily results into the small files ``web/`` reads, and serves it locally.

``python -m fusion_today.webpage build --days DIR --out SITE``   write a complete static site, for any web host
``python -m fusion_today.webpage serve --days DIR``              serve it here, picking up new days as they land
``python -m fusion_today.webpage weeks --results DIR``           rebuild web/data/weeks.json from PyPSA-GB results
"""
import argparse
import csv
import json
import shutil
import tempfile
from datetime import date, timedelta
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB = Path(__file__).parent / "web"
RECENT_DAYS = 7
# Kept on the page for comparison however old they get.
COMPARISON_DAYS = {
    "2026-12-22": "Less wind, so gas set a high price",
    "2026-10-25": "Prices near zero overnight",
    "2026-06-14": "Prices too low from 2am to 10:30am",
}
FUELS = {
    "Wind": ["WIND"], "Gas": ["CCGT", "OCGT"], "Nuclear": ["NUCLEAR"], "Biomass": ["BIOMASS"],
    "Hydro": ["NPSHYD"], "Other": ["COAL", "OIL", "OTHER"],
}

# One entry per PyPSA-GB run on the page. Paths are relative to the results folder.
MODEL_WEEKS = [
    {"id": "winter", "title": "Winter week", "dates": "10 to 16 February 2024",
     "hourly": "fusion-test-week/hourly_results_2024-02-10_to_16.csv",
     "without": "fusion-test-week/Fusion_2024_baseline", "with": "fusion-test-week/Fusion_2024_tokamak"},
    {"id": "windy", "title": "Windy, cheap week", "dates": "9 to 15 April 2024",
     "hourly": "fusion-windy-week/hourly_results_2024-04-09_to_15.csv",
     "without": "fusion-windy-week/Fusion_2024_windy_baseline",
     "with": "fusion-windy-week/Fusion_2024_windy_tokamak"},
    # The model can only price a start in balancing as a surcharge on every hour fusion wasn't scheduled. It isn't a
    # real cost, so it comes off the model's balancing cost, and the start that happened is counted once.
    {"id": "windy-limits", "title": "Same windy week, with limits on starting and stopping",
     "dates": "9 to 15 April 2024",
     "note": "Here the plant can't run below half output, must stay on or off for at least 10 hours, and pays £32k "
             "each time it starts. That changed little: the operator wanted it running all week, so it started once "
             "and never stopped. Five hours count twice, as half sold and half switched on.",
     "hourly": "fusion-windy-week/hourly_results_limits_2024-04-09_to_15.csv",
     "without": "fusion-windy-week/Fusion_2024_windy_baseline",
     "with": "fusion-windy-week/Fusion_2024_windy_tokamak_limits",
     "start_cost_gbp": 32000, "balancing_surcharge": 16},
]
RUNNING_COST = 12.0  # GBP/MWh, as in the PyPSA-GB fusion study
OFFER_PRICE = 13.2  # GBP/MWh paid when the operator switches fusion on


def mean(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None


def energy_mix(half_hours: list[dict]) -> dict[str, float]:
    """Average MW by source over the day. Pumped storage is left out: it stores power rather than making it."""
    mix = {name: mean([sum(h["generation_mw"].get(c) or 0 for c in codes) for h in half_hours])
           for name, codes in FUELS.items()}
    mix["Net imports"] = mean([sum(v or 0 for c, v in h["generation_mw"].items() if c.startswith("INT"))
                               for h in half_hours])
    solar = mean([h["embedded_solar_mw"] for h in half_hours])
    if solar is not None:
        mix["Solar"] = solar
        mix["Wind"] += mean([h["embedded_wind_mw"] for h in half_hours]) or 0
    return {name: round(mw) for name, mw in mix.items()}


def slim_day(document: dict) -> dict:
    """The part of a day's result file that the page shows."""
    half_hours = document["half_hours"]
    return {
        "date": document["date"], "plant": document["plant"], "summary": document["summary"],
        "half_hours": [{"start": h["start_utc"], "price": h["market_price"], "sold": h["fusion"]["sold_mwh"],
                        "down": h["fusion"]["turned_down_mwh"], "up": h["fusion"]["turned_up_mwh"],
                        "revenue": h["fusion"]["revenue_gbp"]} for h in half_hours],
        "mix_mw": energy_mix(half_hours),
        "small_scale_included": any(h["embedded_solar_mw"] is not None for h in half_hours),
        # The page shows no weather, so it doesn't carry the Met Office line.
        "attribution": [line for line in document["attribution"] if "Met Office" not in line],
    }


def build_data(days: Path, out: Path) -> None:
    """Write the index and one file per day shown: the latest week, plus the comparison days that exist."""
    found = {path.stem: path for path in days.glob("????-??-??.json")}
    if not found:
        raise SystemExit(f"No daily results in {days}. Run the pipeline with --out first.")
    latest = max(found)
    since = (date.fromisoformat(latest) - timedelta(days=RECENT_DAYS)).isoformat()
    shown = sorted((d for d in found if d > since or d in COMPARISON_DAYS), reverse=True)

    out.mkdir(parents=True, exist_ok=True)
    index = []
    for day in shown:
        slim = slim_day(json.loads(found[day].read_text()))
        (out / f"day-{day}.json").write_text(json.dumps(slim, separators=(",", ":")))
        index.append({"date": day, "note": COMPARISON_DAYS.get(day, ""),
                      "profit_gbp": slim["summary"]["profit_gbp"],
                      "capacity_factor": slim["summary"]["capacity_factor"]})
    (out / "index.json").write_text(json.dumps({"latest": latest, "days": index}, indent=1))


def build(days: Path, out: Path) -> None:
    shutil.copytree(WEB, out, dirs_exist_ok=True)
    build_data(days, out / "data")


def serve(days: Path, host: str, port: int) -> None:
    """Serve the page, rebuilding its data whenever it is opened."""
    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.split("?")[0] == "/data/index.json":
                build_data(days, Path(self.directory) / "data")
            super().do_GET()

        def end_headers(self) -> None:
            self.send_header("Cache-Control", "no-cache")
            super().end_headers()

    with tempfile.TemporaryDirectory() as site:
        build(days, Path(site))
        with ThreadingHTTPServer((host, port), partial(Handler, directory=site)) as server:
            print(f"Results page on http://localhost:{port}", flush=True)
            server.serve_forever()


def gas_mwh(network: Path) -> float:
    """Gas generation in a solved PyPSA network, over its hourly snapshots."""
    import h5py

    with h5py.File(network) as f:
        carriers = dict(zip(f["generators_i"].asstr()[:], f["generators_carrier"].asstr()[:], strict=True))
        gas = [i for i, name in enumerate(f["generators_t_p_i"].asstr()[:]) if carriers[name] in ("CCGT", "OCGT")]
        return float(f["generators_t_p"][:][:, gas].sum())


def model_week(spec: dict, results: Path) -> dict:
    with open(results / spec["hourly"], newline="") as f:
        rows = list(csv.DictReader(f))
    hours = []
    for r in rows:
        sold, final = float(r["fusion_wholesale_mw"]), float(r["fusion_final_mw"])
        price = float(r["price_with_fusion_gbp_mwh"])
        up, down = max(final - sold, 0), max(sold - final, 0)
        if down > 0.5:
            raise ValueError(f"{spec['id']}: fusion is turned down at {r['hour_utc']}, which has no price here yet")
        hours.append({"start": r["hour_utc"].replace(" ", "T") + "Z", "price": price, "sold": round(sold) + 0,
                      "down": 0, "up": round(up), "revenue": round(sold * price + up * OFFER_PRICE, 2)})

    def balancing_cost(case: str) -> float:
        summary = json.loads((results / f"{case}_market_summary.json").read_text())
        return summary["accounting"]["modelled_redispatch_cost_GBP"]

    revenue = sum(h["revenue"] for h in hours)
    generated = sum(h["sold"] + h["up"] for h in hours)
    start_cost = spec.get("start_cost_gbp", 0)
    surcharge = spec.get("balancing_surcharge", 0) * sum(h["up"] for h in hours)
    return {
        "id": spec["id"], "title": spec["title"], "dates": spec["dates"], "note": spec.get("note", ""),
        "hours": hours,
        "hours_sold": sum(h["sold"] > 0 for h in hours), "hours_switched_on": sum(h["up"] > 0 for h in hours),
        "revenue_gbp": revenue, "profit_gbp": revenue - generated * RUNNING_COST - start_cost,
        "start_cost_gbp": start_cost,
        "gas_change_mwh": gas_mwh(results / f"{spec['with']}_balancing.nc")
        - gas_mwh(results / f"{spec['without']}_balancing.nc"),
        "balancing_cost_change_gbp": balancing_cost(spec["with"]) - surcharge - balancing_cost(spec["without"]),
        "model_price_average": mean([h["price"] for h in hours]),
        "real_price_average": mean([float(r["actual_market_index_price_gbp_mwh"]) for r in rows]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(prog="fusion_today.webpage", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "serve"):
        command = commands.add_parser(name)
        command.add_argument("--days", type=Path, required=True, help="folder the pipeline wrote with --out")
        if name == "build":
            command.add_argument("--out", type=Path, required=True, help="folder to write the site to")
        else:
            command.add_argument("--host", default="127.0.0.1")
            command.add_argument("--port", type=int, default=8080)
    commands.add_parser("weeks").add_argument("--results", type=Path, required=True)
    args = parser.parse_args()

    if args.command == "build":
        build(args.days, args.out)
    elif args.command == "serve":
        serve(args.days, args.host, args.port)
    else:
        weeks = [model_week(spec, args.results) for spec in MODEL_WEEKS]
        (WEB / "data").mkdir(exist_ok=True)
        (WEB / "data" / "weeks.json").write_text(json.dumps(weeks, separators=(",", ":")))


if __name__ == "__main__":
    main()
