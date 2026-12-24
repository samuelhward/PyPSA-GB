# Fusion today

How would a 400 MW fusion plant have done on the GB grid yesterday? This fetches the day's real market and weather
data, runs the plant against it, and stores the answer. It stands apart from the PyPSA-GB workflow: nothing here is
read by Snakemake.

## Run it

You need Docker. From this folder:

```bash
docker compose run --rm pipeline                                          # yesterday
docker compose run --rm pipeline run --from 2026-12-01 --to 2026-12-23    # a backfill: same job, other dates
docker compose run --rm pipeline rebuild                                  # redo results from stored raw data
docker compose --profile daily up -d scheduler                            # every morning at 09:30 London time
docker compose exec db psql -U fusion -c "SELECT * FROM marts.fusion_day" # look at the results
```

A day takes about 20 seconds. Add `--out /out` to write one JSON file per day, for a web page to read.

Without Docker: `pip install -r fusion_today/requirements.txt`, set `DATABASE_URL` to a Postgres database, and run
`python -m fusion_today run` from the repository root.

## The results page

`web/` is a plain static page: HTML, CSS and one script, no build step. `webpage.py` writes the small JSON files it reads.

```bash
docker compose run --rm pipeline run --out /out          # a day for it to show
docker compose --profile web up -d web                    # then open http://localhost:8080
python -m fusion_today.webpage build --days DIR --out SITE   # or write a static site for any web host
```

It shows the latest day, the six before it and three fixed comparison days (`COMPARISON_DAYS`). Below them are the
PyPSA-GB model weeks in `web/data/weeks.json`. To add a week, add an entry to `MODEL_WEEKS` and run
`python -m fusion_today.webpage weeks --results DIR` on a folder of solved results. Set `earnings_hold` to False for a week
whose market failed the benchmark: the page then compares its prices with real ones and shows no earnings. The two parts use different methods,
so the page keeps them apart.

## Where the data comes from

All free, with no key.

| Source | What | When yesterday is ready | If it is missing |
|---|---|---|---|
| Elexon | Wholesale price (market index), system price and imbalance, output by fuel | About 00:45 | The day fails and is logged |
| Elexon | Wind farms turned down | About 00:20 | Noted, day still runs |
| NESO | National demand, small-scale wind and solar | About 08:20 | Noted. This feed holds recent weeks only |
| Met Office 2 km UK model, on AWS | Wind at 100 m, temperature, sunshine at eight sites | Within hours | Noted. The archive holds two years |

Weather is stored for context and does not change the fusion result: the real wind output is already in the Elexon data.

## How fusion is run

The plant assumptions match the PyPSA-GB `fusion` study: 400 MW, always available, £12/MWh running cost. For each
half-hour (`plant.py`):

1. **Market.** It sells full output when the wholesale price is at least £12/MWh, and stays off otherwise.
2. **Balancing.** It is turned down when the grid had too much power and the system price was below £10.80. It keeps
   its market revenue, saves its running cost and pays back £10.80/MWh. If it was off, the grid was short and the
   system price was above £13.20, it is turned up and paid £13.20/MWh. Neither moves more than the actual imbalance.

What this leaves out:

- **Its own effect on prices.** 400 MW would have lowered the price a little, so revenue is on the high side.
- **Local grid limits.** Wind is often turned down because the wires out of Scotland are full. Turning down a plant in
  Nottinghamshire would not help with that, so only the national surplus counts here.
- **Capital and fixed costs.** "Profit" is revenue minus running cost.
- **Ramping.** The plant switches on and off within a half-hour.

## Why not PyPSA-GB itself, every day?

Its historical mode cannot run yesterday: it accepts years up to 2024, its ready-made weather files stop at 2024, its
demand file stops in July 2025, and its power station list is annual.

A cut-down version was tried in December 2026: PyPSA-GB's 2024 gas fleet and pumped storage on a single node, with the
day's real wind, nuclear and imports, and gas costs scaled so the average price matched. It solved in seconds, but only
tracked prices on days when gas was setting them:

| Day | Average price, £/MWh | Typical half-hourly error, £/MWh |
|---|---|---|
| 22 Dec 2026, gas-heavy | 156 | 6 |
| 22 Jul 2026, gas-heavy | 139 | 8 |
| 23 Dec 2026, windy | 116 | 19 |
| 14 Jun 2026, low prices | 48 | 37 |

On 14 June it ran fusion all day, when the real price was too low for 17 of the 48 half-hours. Those are the days that
matter most for this question, so the daily answer uses real prices.

## How the data is kept

Postgres, in three layers (`schema.sql`): `raw` holds what each source returned and is never changed, `staging` holds
typed rows with the latest version of each day, `marts` holds the results. Rerunning a day replaces it. Elexon revises
its figures for weeks, so rerun recent days to pick up changes. `marts.pipeline_run` records every run, including
failures.

One exception: the wind turn-down response is about 15 MB a day, so `raw` keeps only its wind farm rows.

## Tests

```bash
python -m pytest fusion_today/tests    # set TEST_DATABASE_URL to include the database tests
```

## Data licences

Contains BMRS data © Elexon Limited copyright and database right 2026. Supported by National Energy SO Open Data.
Contains Met Office data © British Crown copyright, the Met Office, licensed under CC BY-SA. The JSON files carry these lines.
Publish them with the results.
