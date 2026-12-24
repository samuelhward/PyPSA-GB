from types import SimpleNamespace

import pytest

from fusion_today import __main__ as cli


class Stop(Exception):
    pass


def test_retries_hourly_then_waits_for_the_next_morning(monkeypatch):
    sleeps, outcomes = [], iter([False, True])

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 3:
            raise Stop

    monkeypatch.setattr(cli, "time", SimpleNamespace(sleep=sleep))
    with pytest.raises(Stop):
        cli.run_daily(lambda days: next(outcomes))
    assert sleeps[1] == 3600
    assert all(0 < s <= 25 * 3600 for s in (sleeps[0], sleeps[2]))
