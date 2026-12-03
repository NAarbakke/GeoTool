#!/usr/bin/env python3
"""Download a sharper WORLD elevation grid once while online; afterwards everything runs offline.

Source: NOAA ETOPO 2022 global relief model (land + sea floor, public domain), straight from NCEI.

    python scripts/fetch_elevation.py              # 60 arc-sec (~1.8 km). Download ~0.5 GB, output ~0.3 GB
    python scripts/fetch_elevation.py --res 30     # 30 arc-sec (~0.9 km). Download ~1.6 GB, output ~1 GB

Output: data/elevation/world_etopo2022_<res>s.npz, the same layout as the bundled
world_etopo1_10arcmin.npz (z int16 metres, lat/lon ascending, info). GeoPlots uses the sharpest world grid present.

Needs: numpy + h5py (pip install h5py), used only here to read NOAA's netCDF4 file.
"""
import argparse, shutil, sys, urllib.request
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/elevation"
URL = "https://www.ngdc.noaa.gov/thredds/fileServer/global/ETOPO2022/{r}s/{r}s_surface_elev_netcdf/ETOPO_2022_v1_{r}s_N90W180_surface.nc"


def download(url, dest):
    if dest.exists() and dest.stat().st_size > 0:
        print("already downloaded:", dest); return
    tmp = dest.with_suffix(".part")
    req = urllib.request.Request(url, headers={"User-Agent": "geoplots-fetch/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length", 0)); done = 0
        while chunk := r.read(1 << 22):
            f.write(chunk); done += len(chunk)
            print(f"\r  {done / 1e6:,.0f} / {total / 1e6:,.0f} MB", end="", flush=True)
    print(); shutil.move(tmp, dest)


def pick(f, names):
    for n in names:
        if n in f: return f[n]
    sys.exit(f"Unexpected file layout; variables are {list(f)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--res", type=int, default=60, choices=[60, 30], help="arc-seconds (default 60)")
    ap.add_argument("--keep-download", action="store_true", help="keep the original .nc file afterwards")
    a = ap.parse_args()
    try:
        import h5py
    except ImportError:
        sys.exit("This one-time step needs h5py:  pip install h5py")

    OUT.mkdir(parents=True, exist_ok=True)
    nc = OUT / f"ETOPO_2022_v1_{a.res}s_surface.nc"
    url = URL.format(r=a.res)
    print("GET", url)
    try:
        download(url, nc)
    except Exception as e:
        sys.exit(f"Download failed: {e}\nYou can download it in a browser from {url}\n"
                 f"and save it as {nc}, then run this script again.")

    with h5py.File(nc, "r") as f:
        zv, lat, lon = pick(f, ["z", "elevation", "Band1"]), pick(f, ["lat", "latitude", "y"])[:], pick(f, ["lon", "longitude", "x"])[:]
        z = np.empty(zv.shape, "int16")
        for i in range(0, zv.shape[0], 1000):                      # chunked: keeps memory low
            z[i:i + 1000] = np.clip(np.nan_to_num(zv[i:i + 1000]), -11000, 9000).astype("int16")
    if lat[0] > lat[-1]:
        lat, z = lat[::-1], z[::-1]
    out = OUT / f"world_etopo2022_{a.res}s.npz"
    print("writing", out, z.shape)
    np.savez_compressed(out, z=z, lat=lat.astype("float64"), lon=lon.astype("float64"),
                        info=np.array(f"NOAA ETOPO 2022 ice-surface, {a.res} arc-sec, metres. Public domain. doi:10.25921/fd45-gt74"))
    if not a.keep_download:
        nc.unlink()
    print(f"done: {out}  ({out.stat().st_size / 1e6:,.0f} MB)  elevation {z.min()}..{z.max()} m")


if __name__ == "__main__":
    main()
