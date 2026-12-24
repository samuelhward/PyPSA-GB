"""Weather from the Met Office's 2 km UK model (UKV), read from its public AWS archive.

The archive keeps about two years. Each file holds one variable on the whole grid for one hour (up to 64 MB),
so the reader asks only for the byte ranges it needs.
"""
import io
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta, timezone

import h5py
import httpx
from pydantic import BaseModel
from pyproj import CRS, Transformer

from fusion_today.periods import period_starts

BUCKET = "https://met-office-atmospheric-model-data.s3.eu-west-2.amazonaws.com/uk-deterministic-2km"
ATTRIBUTION = "Contains Met Office data © British Crown copyright, the Met Office, licensed under CC BY-SA"
HUB_HEIGHT_M = 100

WIND_SITES = {  # (longitude, latitude), approximate centres of large wind farm clusters
    "Hornsea": (1.8, 53.9), "East Anglia": (2.5, 52.3), "Moray Firth": (-2.7, 58.2),
    "Irish Sea": (-3.5, 54.0), "Whitelee": (-4.3, 55.7),
}
LAND_SITES = {"London": (-0.1, 51.5), "Birmingham": (-1.9, 52.5), "Glasgow": (-4.25, 55.85)}
VARIABLES = {  # our name: (file name, sites)
    "wind_speed_100m_ms": ("wind_speed_on_height_levels", WIND_SITES),
    "temperature_c": ("temperature_at_screen_level", LAND_SITES),
    "sunshine_wm2": ("radiation_flux_in_shortwave_total_downward_at_surface", LAND_SITES),
}


class WeatherReading(BaseModel):
    valid_utc: datetime
    site: str
    variable: str
    value: float


class _RemoteFile(io.RawIOBase):
    """Seekable read-only view of a URL, fetched in blocks with HTTP range requests."""

    BLOCK = 1 << 18

    def __init__(self, client: httpx.Client, url: str):
        self._client, self._url, self._pos, self._blocks = client, url, 0, {}
        head = client.head(url)
        head.raise_for_status()
        self._size = int(head.headers["content-length"])

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self._pos = offset + {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self._size}[whence]
        return self._pos

    def _block(self, index: int) -> bytes:
        if index not in self._blocks:
            first = index * self.BLOCK
            last = min(first + self.BLOCK, self._size) - 1
            response = self._client.get(self._url, headers={"Range": f"bytes={first}-{last}"})
            response.raise_for_status()
            self._blocks[index] = response.content
        return self._blocks[index]

    def readinto(self, buffer) -> int:
        wanted = max(0, min(len(buffer), self._size - self._pos))
        done = 0
        while done < wanted:
            index, offset = divmod(self._pos + done, self.BLOCK)
            piece = self._block(index)[offset:offset + wanted - done]
            buffer[done:done + len(piece)] = piece
            done += len(piece)
        self._pos += done
        return done


def _read_sites(client: httpx.Client, url: str, sites: dict[str, tuple[float, float]]) -> dict[str, float]:
    """Value at the grid point nearest each site."""
    with _RemoteFile(client, url) as remote, h5py.File(remote, "r") as f:
        grid = f["lambert_azimuthal_equal_area"].attrs
        crs = CRS.from_dict({
            "proj": "laea", "lat_0": float(grid["latitude_of_projection_origin"][0]),
            "lon_0": float(grid["longitude_of_projection_origin"][0]),
            "a": float(grid["semi_major_axis"][0]), "b": float(grid["semi_minor_axis"][0]), "units": "m"})
        to_grid = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        xs, ys = f["projection_x_coordinate"][:], f["projection_y_coordinate"][:]
        data = next(v for v in f.values() if isinstance(v, h5py.Dataset) and v.ndim >= 2
                    and v.shape[-2:] == (len(ys), len(xs)))
        level = ()
        if data.ndim == 3:
            level = (int(abs(f["height"][:] - HUB_HEIGHT_M).argmin()),)
        values = {}
        for site, (lon, lat) in sites.items():
            x, y = to_grid.transform(lon, lat)
            values[site] = float(data[(*level, int(abs(ys - y).argmin()), int(abs(xs - x).argmin()))])
        return values


def _read_hour(variable: str, hour: datetime) -> list[dict]:
    """One variable at one hour, from the run started that hour, else from up to three hours earlier."""
    file_name, sites = VARIABLES[variable]
    with httpx.Client(timeout=90, transport=httpx.HTTPTransport(retries=3)) as client:
        for lead in range(4):
            run = f"{hour - timedelta(hours=lead):%Y%m%dT%H%MZ}"
            url = f"{BUCKET}/{run}/{hour:%Y%m%dT%H%MZ}-PT{lead:04d}H00M-{file_name}.nc"
            try:
                values = _read_sites(client, url, sites)
            except httpx.HTTPError as error:
                if isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (403, 404):
                    continue
                raise OSError(f"{url}: {error}") from None  # httpx errors cannot cross processes
            shift = -273.15 if variable == "temperature_c" else 0.0
            return [{"valid_utc": hour.isoformat(), "site": s, "variable": variable, "value": round(v + shift, 2)}
                    for s, v in values.items()]
    raise LookupError(f"no Met Office file for {variable} at {hour:%Y-%m-%d %H:%M} UTC")


def fetch_weather(_client: httpx.Client, day: date) -> list[dict]:
    """Hourly readings at every site for the settlement day.

    Processes, not threads: h5py holds one global lock while it reads, which would queue the downloads.
    """
    hours = [s.astimezone(timezone.utc) for s in period_starts(day)[::2]]
    jobs = [(variable, hour) for variable in VARIABLES for hour in hours]
    with ProcessPoolExecutor(8) as pool:
        batches = pool.map(_read_hour, *zip(*jobs, strict=True))
        return [reading for batch in batches for reading in batch]
