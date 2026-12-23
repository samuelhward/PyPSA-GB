"""Stations a scenario adds to its thermal fleet, on top of the year's published sources.

``fleet.added_stations_file`` names a CSV of plant that DUKES, REPD, FES and CP30 do not hold, such as a
hypothetical fusion plant. Each row is one station at its WGS84 coordinates, placed on the nearest bus of the
scenario's own network, so one file serves every network model. The stations are added on top: no published
capacity makes way for them.
"""

import logging
from pathlib import Path

import pandas as pd

from scripts.utilities.carrier_definitions import get_carrier_definitions
from scripts.utilities.spatial_utils import map_sites_to_buses

REQUIRED_COLUMNS = {"station_name", "carrier", "capacity_mw", "lat", "lon", "source"}
DATA_SOURCE = "added_stations"


def load_added_stations(path: str | Path) -> pd.DataFrame:
    """Read and check an added-stations file.

    Args:
        path: CSV with the columns of ``REQUIRED_COLUMNS``; capacity is net MW.

    Returns:
        One row per station, numeric columns converted.
    """
    frame = pd.read_csv(path)
    if missing := REQUIRED_COLUMNS.difference(frame.columns):
        raise ValueError(f"Added stations file {path} is missing columns: {sorted(missing)}")
    if frame["station_name"].isna().any() or frame["station_name"].duplicated().any():
        raise ValueError(f"Added stations file {path} needs a unique station_name on every row")
    if frame["source"].isna().any():
        raise ValueError(f"Added stations file {path} needs a source on every row")
    # An unknown carrier would be renamed 'unclassified' and then priced as an OCGT.
    if unknown := sorted(set(frame["carrier"].astype(str)) - set(get_carrier_definitions().index)):
        raise ValueError(f"Added stations file {path} has unknown carriers: {unknown}")
    for column in ("capacity_mw", "lat", "lon"):
        frame[column] = pd.to_numeric(frame[column], errors="raise")
    if frame[["lat", "lon"]].isna().any(axis=None) or not (frame["capacity_mw"] > 0).all():
        raise ValueError(f"Added stations file {path} needs coordinates and a positive capacity_mw on every row")
    return frame


def append_added_stations(thermal_data: pd.DataFrame, network, path: str | Path | None, max_distance_km: float,
                          logger: logging.Logger) -> pd.DataFrame:
    """Append the stations of ``path`` to the thermal table, each at its nearest bus.

    Args:
        thermal_data: Thermal fleet, already mapped to buses.
        network: PyPSA network whose buses the stations connect to.
        path: ``fleet.added_stations_file``; None or empty adds nothing.
        max_distance_km: Furthest a station may be from its bus.
        logger: Logger.

    Returns:
        The thermal table with the added stations, or ``thermal_data`` itself when there are none.
    """
    if not path:
        return thermal_data
    stations = load_added_stations(path)
    if clash := sorted(set(stations["station_name"]) & set(network.generators.index)
                       | set(stations["station_name"]) & set(thermal_data.get("station_name", []))):
        raise ValueError(f"Added stations are already in the fleet: {clash}")
    stations = map_sites_to_buses(network, stations, max_distance_km=max_distance_km)
    # The mapping falls back to the nearest bus at any distance; a declared site that far out is a wrong coordinate.
    if far := stations.loc[stations["distance_km"] > max_distance_km, "station_name"].tolist():
        raise ValueError(f"Added stations have no bus within {max_distance_km} km: {far}")
    for row in stations.itertuples():
        logger.info("Added station %s: %s, %.0f MW at %s (%.1f km)", row.station_name, row.carrier,
                    row.capacity_mw, row.bus, row.distance_km)
    stations = stations.rename(columns={"carrier": "fuel_type"})
    stations["data_source"] = DATA_SOURCE
    return pd.concat([thermal_data, stations], ignore_index=True, sort=False)
