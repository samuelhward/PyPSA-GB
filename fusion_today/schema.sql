-- raw: what each source returned, never changed. staging: typed, latest version only. marts: what the app reads.
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS marts;

CREATE TABLE IF NOT EXISTS raw.response (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source          text NOT NULL,
    settlement_date date NOT NULL,
    retrieved_at    timestamptz NOT NULL DEFAULT now(),
    payload         jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS response_latest ON raw.response (settlement_date, source, id DESC);

CREATE TABLE IF NOT EXISTS staging.half_hour (
    settlement_date     date NOT NULL,
    period              smallint NOT NULL,
    start_utc           timestamptz NOT NULL,
    market_price        double precision NOT NULL,
    system_price        double precision NOT NULL,
    imbalance_mwh       double precision NOT NULL,
    generation_mw       jsonb NOT NULL,
    wind_turned_down_mw double precision,
    national_demand_mw  double precision,
    embedded_wind_mw    double precision,
    embedded_solar_mw   double precision,
    PRIMARY KEY (settlement_date, period)
);

CREATE TABLE IF NOT EXISTS staging.weather (
    settlement_date date NOT NULL,
    valid_utc       timestamptz NOT NULL,
    site            text NOT NULL,
    variable        text NOT NULL,
    value           double precision NOT NULL,
    PRIMARY KEY (valid_utc, site, variable)
);

CREATE TABLE IF NOT EXISTS marts.fusion_half_hour (
    settlement_date  date NOT NULL,
    plant            text NOT NULL,
    period           smallint NOT NULL,
    sold_mwh         double precision NOT NULL,
    turned_down_mwh  double precision NOT NULL,
    turned_up_mwh    double precision NOT NULL,
    generated_mwh    double precision NOT NULL,
    revenue_gbp      double precision NOT NULL,
    running_cost_gbp double precision NOT NULL,
    profit_gbp       double precision NOT NULL,
    PRIMARY KEY (settlement_date, plant, period)
);

CREATE TABLE IF NOT EXISTS marts.fusion_day (
    settlement_date  date NOT NULL,
    plant            text NOT NULL,
    assumptions      jsonb NOT NULL,
    generated_mwh    double precision NOT NULL,
    capacity_factor  double precision NOT NULL,
    revenue_gbp      double precision NOT NULL,
    running_cost_gbp double precision NOT NULL,
    profit_gbp       double precision NOT NULL,
    turned_down_mwh  double precision NOT NULL,
    turned_up_mwh    double precision NOT NULL,
    price_captured   double precision,
    price_average    double precision NOT NULL,
    periods_sold     smallint NOT NULL,
    periods          smallint NOT NULL,
    PRIMARY KEY (settlement_date, plant)
);

CREATE TABLE IF NOT EXISTS marts.pipeline_run (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    settlement_date date NOT NULL,
    finished_at     timestamptz NOT NULL DEFAULT now(),
    status          text NOT NULL CHECK (status IN ('ok', 'failed')),
    notes           text[] NOT NULL DEFAULT '{}'
);
