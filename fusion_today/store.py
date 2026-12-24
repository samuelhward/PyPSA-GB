"""Postgres storage. Loading a day replaces that day's rows, so a rerun never duplicates anything."""
from datetime import date
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

SCHEMA = Path(__file__).with_name("schema.sql")


def connect(url: str) -> psycopg.Connection:
    """Open the database and create any missing tables."""
    connection = psycopg.connect(url)
    connection.execute(SCHEMA.read_text())
    connection.commit()
    return connection


def save_raw(connection: psycopg.Connection, day: date, raw: dict[str, list[dict]]) -> None:
    """Append one row per source."""
    for source, payload in raw.items():
        connection.execute("INSERT INTO raw.response (source, settlement_date, payload) VALUES (%s, %s, %s)",
                           (source, day, Jsonb(payload)))


def load_raw(connection: psycopg.Connection, day: date) -> dict[str, list[dict]]:
    """The latest response of each source for the day."""
    return dict(connection.execute(
        "SELECT DISTINCT ON (source) source, payload FROM raw.response WHERE settlement_date = %s "
        "ORDER BY source, id DESC", (day,)).fetchall())


def raw_days(connection: psycopg.Connection) -> list[date]:
    """Every day with raw data, oldest first."""
    return [d for (d,) in connection.execute(
        "SELECT DISTINCT settlement_date FROM raw.response ORDER BY settlement_date")]


def replace_day(connection: psycopg.Connection, table: str, day: date, rows: list[dict],
                plant: str | None = None) -> None:
    """Swap the day's rows in ``schema.table`` (only ``plant``'s rows, for the plant tables)."""
    target = sql.Identifier(*table.split("."))
    key = {"settlement_date": day} | ({"plant": plant} if plant else {})
    where = sql.SQL(" AND ").join(sql.SQL("{} = %s").format(sql.Identifier(k)) for k in key)
    connection.execute(sql.SQL("DELETE FROM {} WHERE {}").format(target, where), list(key.values()))
    for row in rows:
        row = {k: Jsonb(v) if isinstance(v, dict) else v for k, v in (key | row).items()}
        connection.execute(sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            target, sql.SQL(", ").join(map(sql.Identifier, row)),
            sql.SQL(", ").join(sql.Placeholder() * len(row))), list(row.values()))


def log_run(connection: psycopg.Connection, day: date, status: str, notes: list[str]) -> None:
    """Record how a run went, so a missed day is visible."""
    connection.execute("INSERT INTO marts.pipeline_run (settlement_date, status, notes) VALUES (%s, %s, %s)",
                       (day, status, notes))
