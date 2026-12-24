"""Needs an empty scratch Postgres database: set TEST_DATABASE_URL to run."""
import os
from datetime import date

import pytest

from fusion_today import pipeline, store
from fusion_today.plant import Plant
from fusion_today.tests.test_market import payload

DAY = date(2001, 1, 1)
URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")


@pytest.fixture
def db():
    with store.connect(URL) as connection:
        yield connection
        for table in ("raw.response", "staging.half_hour", "staging.weather", "marts.fusion_half_hour",
                      "marts.fusion_day", "marts.pipeline_run"):
            connection.execute(f"DELETE FROM {table} WHERE settlement_date = %s", (DAY,))


def count(db, table):
    return db.execute(f"SELECT count(*) FROM {table} WHERE settlement_date = %s", (DAY,)).fetchone()[0]


def test_rerun_and_rebuild_do_not_duplicate(db, monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "fetch", lambda client, day: (payload(range(1, 49)), []))
    assert pipeline.run_day(db, DAY, Plant(), tmp_path)
    assert pipeline.run_day(db, DAY, Plant())
    assert pipeline.run_day(db, DAY, Plant(), refetch=False)
    assert count(db, "raw.response") == 6
    assert count(db, "staging.half_hour") == count(db, "marts.fusion_half_hour") == 48
    assert count(db, "marts.fusion_day") == 1
    assert (tmp_path / "2001-01-01.json").exists()


def test_late_data_is_logged_and_keeps_the_earlier_result(db, monkeypatch):
    monkeypatch.setattr(pipeline, "fetch", lambda client, day: (payload(range(1, 49)), []))
    assert pipeline.run_day(db, DAY, Plant())
    monkeypatch.setattr(pipeline, "fetch", lambda client, day: (payload(range(1, 40)), []))
    assert not pipeline.run_day(db, DAY, Plant())
    assert count(db, "marts.fusion_day") == 1
    status = db.execute("SELECT status FROM marts.pipeline_run WHERE settlement_date = %s ORDER BY id DESC",
                        (DAY,)).fetchone()[0]
    assert status == "failed"
