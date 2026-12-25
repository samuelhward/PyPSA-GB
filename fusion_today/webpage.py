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

# One entry per PyPSA-GB week on the page. Paths are relative to the results folder. A provisional week's market does
# not match the real grid well enough for one earnings figure, so it is shown as a price comparison and a range: one
# case per price fusion asks to be switched on in balancing.
BENCHMARK = "fusion-benchmark/hourly_model_vs_real.csv"
RUNS = "fusion-corrected-weeks"
MODEL_WEEKS = [
    {"id": "winter", "title": "Winter week", "dates": "10 to 16 February 2024", "provisional": False,
     "without": "Fusion_2024_baseline", "with": "Fusion_2024_tokamak", "hourly": "hourly_results_tokamak.csv"},
    {"id": "windy", "title": "Windy, cheap week", "dates": "9 to 15 April 2024", "provisional": True,
     "without": "Fusion_2024_windy_baseline",
     "cases": [{"offer": 13.2, "hourly": "hourly_results_windy_tokamak.csv"},
               {"offer": 96.0, "hourly": "hourly_results_windy_tokamak_high_offer.csv"}]},
]
RUNNING_COST = 12.0  # GBP/MWh, as in the PyPSA-GB fusion study
START_COST = 32_000  # GBP per start of the 400 MW plant, from published fusion studies
RUNNING_MW = 0.5  # below this the solver means zero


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


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def summary(results: Path, case: str) -> dict:
    return json.loads((results / RUNS / f"{case}_market_summary.json").read_text())


def dispatch(rows: list[dict]) -> list[tuple[float, float]]:
    """MW sold in the wholesale market and MW added by the operator, for each hour."""
    pairs = []
    for r in rows:
        sold, final = float(r["fusion_wholesale_mw"]), float(r["fusion_final_mw"])
        if sold - final > RUNNING_MW:
            raise ValueError(f"fusion is turned down at {r['hour_utc']}, which has no price here yet")
        pairs.append((sold, max(final - sold, 0)))
    return pairs


def start_time(row: dict) -> str:
    return row["hour_utc"].replace(" ", "T") + "Z"


def settled_week(spec: dict, results: Path) -> dict:
    """What fusion earned hour by hour, and what it changed on the grid. It sells everything it makes."""
    rows = read_csv(results / RUNS / spec["hourly"])
    hours = []
    for r, (sold, up) in zip(rows, dispatch(rows), strict=True):
        if up > RUNNING_MW:
            raise ValueError(f"{spec['id']}: fusion is switched on in balancing, so show this week as a range")
        price = float(r["price_with_fusion_gbp_mwh"])
        hours.append({"start": start_time(r), "price": price, "sold": round(sold) + 0, "down": 0, "up": 0,
                      "revenue": round(sold * price, 2)})
    running_cost = sum(h["sold"] for h in hours) * RUNNING_COST
    revenue = sum(h["revenue"] for h in hours)
    real_revenue = sum(h["sold"] * float(r["actual_market_index_price_gbp_mwh"])
                       for h, r in zip(hours, rows, strict=True))
    cost = {case: summary(results, spec[case])["accounting"]["modelled_redispatch_cost_GBP"]
            for case in ("with", "without")}
    gas = {case: gas_mwh(results / RUNS / f"{spec[case]}_balancing.nc") for case in ("with", "without")}
    return {
        "hours": hours, "hours_sold": sum(h["sold"] > 0 for h in hours),
        "revenue_gbp": revenue, "profit_gbp": revenue - running_cost,
        "profit_at_real_prices_gbp": real_revenue - running_cost,
        "gas_change_mwh": gas["with"] - gas["without"], "balancing_cost_change_gbp": cost["with"] - cost["without"],
    }


def case_result(rows: list[dict], offer: float) -> dict:
    """One end of a provisional week's range: what is left after running and start-up costs."""
    pairs = dispatch(rows)
    running = [sold + up > RUNNING_MW for sold, up in pairs]
    starts = sum(on and not before for before, on in zip([False, *running], running))
    revenue = sum(sold * float(r["price_with_fusion_gbp_mwh"]) + up * offer
                  for r, (sold, up) in zip(rows, pairs, strict=True))
    generated = sum(sold + up for sold, up in pairs)
    return {"offer": offer, "hours_running": sum(running), "starts": starts,
            "profit_gbp": revenue - generated * RUNNING_COST - starts * START_COST}


def provisional_week(spec: dict, results: Path) -> dict:
    """The model's market, without fusion, against the real one, and fusion's earnings as a range."""
    runs = [read_csv(results / RUNS / case["hourly"]) for case in spec["cases"]]
    rows = runs[0]
    real = [float(r["actual_market_index_price_gbp_mwh"]) for r in rows]
    model = [float(r["price_no_fusion_gbp_mwh"]) for r in rows]
    benchmark = {r["hour_utc"]: r for r in read_csv(results / BENCHMARK)}
    gas = summary(results, spec["without"])["redispatch"]["by_carrier"]["CCGT"]["increase_MWh"]
    return {
        "hours": [{"start": start_time(r), "price": m, "real": p} for r, m, p in zip(rows, model, real, strict=True)],
        "cases": [case_result(run, case["offer"]) for run, case in zip(runs, spec["cases"], strict=True)],
        "hours_sold": sum(sold > RUNNING_MW for sold, _ in dispatch(rows)),
        "real_hours_above_cost": sum(p >= RUNNING_COST for p in real),
        "model_price_average": mean(model), "real_price_average": mean(real),
        "gas_turned_up_mw": gas / len(rows),
        "real_gas_turned_up_mw": mean([float(benchmark[r["hour_utc"]]["real_ccgt_turned_up_mw"]) for r in rows]),
    }


def model_week(spec: dict, results: Path) -> dict:
    return {"id": spec["id"], "title": spec["title"], "dates": spec["dates"], "provisional": spec["provisional"],
            **(provisional_week if spec["provisional"] else settled_week)(spec, results)}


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
