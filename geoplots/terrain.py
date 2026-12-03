"""Elevation grids: load the sharpest world DEM present, sample bilinearly, resample to the map grid.

Grids are whole-world ``.npz`` files with ``z[i, j]`` at ``(lat[i], lon[j])``, both ascending.
Large grids are unpacked once into ``data/elevation/cache/`` as ``.npy`` files so they can be
memory-mapped (``np.load(..., mmap_mode="r")``); only the rows a view needs are then read.
Needs numpy only (no scipy, no GDAL).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from matplotlib.colors import LightSource

from .data import ROOT
from .styles import cmap

ELEV = ROOT / "data" / "elevation"
SOURCES = ["world_etopo2022_30s.npz", "world_etopo2022_60s.npz", "world_etopo1_10arcmin.npz"]
MMAP_THRESHOLD = 40e6     # bytes: unpack and memory-map grids larger than this


@dataclass
class DEM:
    z: np.ndarray            # int16/float, possibly a memmap
    lat: np.ndarray
    lon: np.ndarray
    name: str

    @property
    def dlat(self) -> float:
        return float(self.lat[1] - self.lat[0])

    @property
    def dlon(self) -> float:
        return float(self.lon[1] - self.lon[0])

    @property
    def res_m(self) -> float:
        """Approximate cell size in metres (north–south)."""
        return self.dlat * 111_320

    @property
    def nx(self) -> int:
        """Columns per 360° (the last column duplicates the first when lon spans -180..180)."""
        return int(round(360 / self.dlon))

    def sample(self, lon, lat) -> np.ndarray:
        """Bilinear sample at arrays of lon/lat (degrees). Longitudes wrap; NaN in → NaN out."""
        lon = np.asarray(lon, float); lat = np.asarray(lat, float)
        shape = np.broadcast(lon, lat).shape
        lon = np.broadcast_to(lon, shape).ravel(); lat = np.broadcast_to(lat, shape).ravel()
        out = np.full(lon.shape, np.nan, dtype="float32")
        ok = np.isfinite(lon) & np.isfinite(lat)
        if not ok.any():
            return out.reshape(shape)
        lo, la = lon[ok], np.clip(lat[ok], self.lat[0], self.lat[-1])
        fy = (la - self.lat[0]) / self.dlat
        fx = ((lo - self.lon[0]) % 360.0) / self.dlon
        y0 = np.clip(np.floor(fy).astype(np.int64), 0, len(self.lat) - 2)
        x0 = np.floor(fx).astype(np.int64) % self.nx
        x1 = (x0 + 1) % self.nx
        ty = (fy - y0).astype("float32"); tx = (fx - np.floor(fx)).astype("float32")
        r0, r1 = int(y0.min()), int(y0.max()) + 2
        sub = np.asarray(self.z[r0:r1])          # read only the rows needed
        yy = y0 - r0
        z00 = sub[yy, x0].astype("float32"); z01 = sub[yy, x1].astype("float32")
        z10 = sub[yy + 1, x0].astype("float32"); z11 = sub[yy + 1, x1].astype("float32")
        out[ok] = (z00 * (1 - tx) * (1 - ty) + z01 * tx * (1 - ty) + z10 * (1 - tx) * ty + z11 * tx * ty)
        return out.reshape(shape)


def available_sources() -> list[Path]:
    return [ELEV / s for s in SOURCES if (ELEV / s).exists()]


def _mmap_cache(path: Path):
    cache = ELEV / "cache" / path.stem
    zf = cache / "z.npy"
    if not zf.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with np.load(path) as d:
            np.save(cache / "lat.npy", d["lat"]); np.save(cache / "lon.npy", d["lon"])
            np.save(zf, d["z"])
    return np.load(zf, mmap_mode="r"), np.load(cache / "lat.npy"), np.load(cache / "lon.npy")


@lru_cache(maxsize=4)
def load_dem(path: str | None = None) -> DEM:
    """Load a DEM: an explicit path, else the sharpest world grid present."""
    if path:
        p = Path(path)
        if not p.is_absolute() and not p.exists():
            p = ELEV / p if (ELEV / p).exists() else ROOT / p
    else:
        srcs = available_sources()
        if not srcs:
            raise FileNotFoundError(f"No elevation grid found in {ELEV}")
        p = srcs[0]
    if not p.exists():
        raise FileNotFoundError(f"Elevation file not found: {p}")
    if p.stat().st_size > MMAP_THRESHOLD:
        z, lat, lon = _mmap_cache(p)
    else:
        with np.load(p) as d:
            z, lat, lon = d["z"].astype("float32"), d["lat"], d["lon"]
    if lat[0] > lat[-1]:
        lat, z = lat[::-1], z[::-1]
    return DEM(z=z, lat=np.asarray(lat, float), lon=np.asarray(lon, float), name=p.name)


def choose_resolution(view_w_m: float, view_h_m: float, out_px: float, dem: DEM,
                      px_per_cell: float = 1.5, max_cells: int | None = None) -> float:
    """Grid cell size in metres: ~one cell per 1–2 output pixels, never finer than the source."""
    res = max(view_w_m / max(out_px / px_per_cell, 1), dem.res_m)
    if max_cells:
        res = max(res, view_w_m / max_cells, view_h_m / max_cells)
    return res


def grid(display, view, res_m: float, dem: DEM):
    """Resample the DEM onto a regular metre grid in the display projection.

    Returns xs, ys (cell centres) and z (rows = ys ascending). Cells outside the projection
    (e.g. behind an orthographic globe) are NaN.
    """
    x0, y0, x1, y1 = view
    xs = np.arange(x0 + res_m / 2, x1, res_m)
    ys = np.arange(y0 + res_m / 2, y1, res_m)
    X, Y = np.meshgrid(xs, ys)
    lon, lat = display.inv(X, Y)
    z = dem.sample(lon, lat)
    return xs, ys, z


def auto_vert_exag(res_m: float) -> float:
    """Hillshade vertical exaggeration that gives a similar look at any grid spacing."""
    return 0.06 * res_m / 5_000


def shade(z, theme: dict, res_m: float, azimuth=315, altitude=40, vert_exag=None, blend="soft",
          vmax=None, sea_depth=None) -> np.ndarray:
    """Shaded relief RGBA: land colormap above 0 m, sea colormap below, hard edge at 0 m."""
    land = cmap(theme["terrain_land"], "land")
    sea = cmap(theme["terrain_sea"], "sea")
    ls = LightSource(azdeg=azimuth, altdeg=altitude)
    nan = ~np.isfinite(z)
    zz = np.where(nan, 0, z)
    zl = np.where(zz > 0, zz, 0)
    zs = np.where(zz <= 0, zz, 0)
    vmax = vmax or max(1000.0, float(np.nanpercentile(zl[zl > 0], 99.5)) if (zl > 0).any() else 1000.0)
    depth = sea_depth or max(1000.0, float(-np.nanpercentile(zs[zs < 0], 1)) if (zs < 0).any() else 1000.0)
    ve = vert_exag if vert_exag is not None else auto_vert_exag(res_m)
    blend = {"overlay": "overlay", "hsv": "hsv", "soft": "soft"}.get(blend, "soft")
    rgb_land = ls.shade(zl, cmap=land, vert_exag=ve, dx=res_m, dy=res_m, blend_mode=blend, vmin=0, vmax=vmax)
    rgb_sea = sea(np.clip((zs + depth) / depth, 0, 1))
    rgb = np.where((zz > 0)[..., None], rgb_land, rgb_sea)
    rgb[..., 3] = np.where(nan, 0.0, 1.0)
    return rgb


def everest_check() -> float:
    return float(load_dem().sample(86.925, 27.988))
