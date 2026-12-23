"""Stations a scenario adds to its fleet (fleet.added_stations_file), and the fusion carrier they bring in."""

import logging

import pandas as pd
import pypsa
import pytest

from config.config_loader import load_defaults
from scripts.generators.added_stations import DATA_SOURCE, append_added_stations, load_added_stations
from scripts.generators.apply_marginal_costs import apply_marginal_costs_to_network
from scripts.generators.integrate_thermal_generators import add_thermal_generators

LOG = logging.getLogger(__name__)
FUSION_FILE = "data/generators/fusion_stations.csv"
ROW = {"station_name": "Plant", "carrier": "fusion", "capacity_mw": 400.0, "lat": 53.36, "lon": -0.807, "source": "test"}


@pytest.fixture
def network() -> pypsa.Network:
    """Two buses in OSGB36 metres: Keadby, about 17 km from West Burton, and Torness."""
    n = pypsa.Network()
    n.add("Bus", "Keadby", x=487413.7, y=400442.5)
    n.add("Bus", "Torness", x=368385.8, y=670040.7)
    return n


@pytest.fixture
def fleet() -> pd.DataFrame:
    return pd.DataFrame({"station_name": ["Gas"], "fuel_type": ["CCGT"], "capacity_mw": [500.0], "bus": ["Torness"]})


def _write(tmp_path, *rows):
    path = tmp_path / "stations.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def test_no_file_leaves_the_fleet_as_it_is(network, fleet):
    assert load_defaults()["fleet"]["added_stations_file"] is None
    assert append_added_stations(fleet, network, None, 100.0, LOG) is fleet


def test_fusion_station_reaches_the_network_at_its_nearest_bus(network, fleet):
    data = append_added_stations(fleet, network, FUSION_FILE, 100.0, LOG)
    pd.testing.assert_frame_equal(data.loc[[0], fleet.columns], fleet)
    assert data.at[1, "data_source"] == DATA_SOURCE
    add_thermal_generators(network, data, solve_mode="LP")
    plant = network.generators.loc["West Burton Tokamak"]
    assert (plant["carrier"], plant["bus"], plant["p_nom"]) == ("fusion", "Keadby", 400.0)


@pytest.mark.parametrize("config, expected", [({}, 12.0), ({"marginal_costs": {"fusion_mc": 4.0}}, 4.0)])
def test_fusion_takes_its_own_marginal_cost(network, config, expected):
    network.add("Generator", "tokamak", bus="Keadby", carrier="fusion", p_nom=400.0)
    apply_marginal_costs_to_network(network, {}, 85.0, config)
    assert network.generators.at["tokamak", "marginal_cost"] == pytest.approx(expected)


def test_code_default_is_the_base_default():
    assert load_defaults()["marginal_costs"]["fusion_mc"] == 12.0


@pytest.mark.parametrize("change, message", [
    ({"carrier": "fussion"}, "unknown carriers"),
    ({"capacity_mw": 0}, "positive capacity_mw"),
    ({"lat": None}, "needs coordinates"),
    ({"source": None}, "needs a source"),
])
def test_bad_rows_are_refused(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        load_added_stations(_write(tmp_path, {**ROW, **change}))


def test_duplicate_or_distant_stations_are_refused(tmp_path, network, fleet):
    with pytest.raises(ValueError, match="already in the fleet"):
        append_added_stations(fleet, network, _write(tmp_path, {**ROW, "station_name": "Gas"}), 100.0, LOG)
    with pytest.raises(ValueError, match="no bus within"):
        append_added_stations(fleet, network, _write(tmp_path, ROW), 1.0, LOG)
