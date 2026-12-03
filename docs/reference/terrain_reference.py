"""Reference terrain renders (verified offline): ridgeline, hillshade + rings, tilted 3D.

Usage:  python reference/terrain_reference.py .  out_dir/
Needs only numpy, shapely, pyproj, matplotlib (no scipy, no GDAL).
"""
import json, sys
from pathlib import Path
import numpy as np
import shapely
from shapely.geometry import shape, Point
from shapely.ops import unary_union
from pyproj import CRS, Transformer, Geod
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.colors import LightSource, LinearSegmentedColormap
from matplotlib import patheffects as pe

ROOT, OUT = Path(sys.argv[1]), Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
for f in (ROOT / "vendor/fonts").glob("*.ttf"):
    fm.fontManager.addfont(str(f))
plt.rcParams["font.family"] = "Inter"

# ---------- data ----------
dem = np.load(ROOT / "data/elevation/world_etopo1_10arcmin.npz")
Z, LAT, LON = dem["z"].astype("float32"), dem["lat"], dem["lon"]

def sample(lon, lat):
    """Bilinear sample of the global grid at arrays of lon/lat (degrees)."""
    fx = (lon - LON[0]) / (LON[1] - LON[0]); fy = (lat - LAT[0]) / (LAT[1] - LAT[0])
    x0 = np.clip(np.floor(fx).astype(int), 0, len(LON) - 2); y0 = np.clip(np.floor(fy).astype(int), 0, len(LAT) - 2)
    tx, ty = fx - x0, fy - y0
    return (Z[y0, x0] * (1 - tx) * (1 - ty) + Z[y0, x0 + 1] * tx * (1 - ty)
            + Z[y0 + 1, x0] * (1 - tx) * ty + Z[y0 + 1, x0 + 1] * tx * ty)

countries = json.loads((ROOT / "data/naturalearth/pov/10m_admin_0_countries_ind.geojson").read_text())["features"]
india = unary_union([shape(f["geometry"]) for f in countries if f["properties"]["ADM0_A3"] == "IND"])
c = india.centroid
aeqd = CRS.from_proj4(f"+proj=aeqd +lat_0={c.y} +lon_0={c.x} +datum=WGS84 +units=m")
FWD = Transformer.from_crs(4326, aeqd, always_xy=True); INV = Transformer.from_crs(aeqd, 4326, always_xy=True)
proj = lambda g: shapely.transform(g, lambda x, y: FWD.transform(x, y), interleaved=False)
india_m = proj(india).simplify(2000)

# Resample DEM onto a regular metre grid in AEQD (correct shapes, equal-distance pixels)
xmin, ymin, xmax, ymax = india_m.buffer(600_000).bounds
def grid(res_m):
    xs = np.arange(xmin, xmax, res_m); ys = np.arange(ymin, ymax, res_m)
    X, Y = np.meshgrid(xs, ys)
    lo, la = INV.transform(X, Y)
    return xs, ys, sample(lo, la)

geod = Geod(ellps="WGS84")
DEL, BOM = (77.21, 28.61), (72.88, 19.08)

def rings_m(kms):
    return [(km, india_m.buffer(km * 1000, quad_segs=24)) for km in kms]

def boundary_xy(g):
    for part in getattr(g, "geoms", [g]):
        for r in [part.exterior, *part.interiors]:
            yield np.asarray(r.coords)

# ---------- 1. Ridgeline ("Joy Division") ----------
def ridgeline():
    xs, ys, z = grid(9_000)
    z = np.clip(z, 0, None)
    step = 4                                   # one line every 4 rows (~36 km)
    rows = list(range(0, z.shape[0], step))[::-1]   # draw far (north) first
    fig, ax = plt.subplots(figsize=(10, 11), dpi=150)
    bg = "#0d0d12"; fig.patch.set_facecolor(bg); ax.set_facecolor(bg)
    scale = 40.0                               # metres of y offset per metre of elevation
    from matplotlib.collections import LineCollection
    for i, r in enumerate(rows):
        y = ys[r] + z[r] * scale
        ax.fill_between(xs, ys[r] - 1e5, y, color=bg, zorder=i, lw=0)
        seg = np.stack([np.c_[xs[:-1], y[:-1]], np.c_[xs[1:], y[1:]]], axis=1)
        onland = (z[r][:-1] > 0) | (z[r][1:] > 0)          # bright over land, faint over sea
        cols = np.where(onland[:, None], [0.95, 0.93, 0.90, 1.0], [0.95, 0.93, 0.90, 0.18])
        ax.add_collection(LineCollection(seg, colors=cols, linewidths=0.8, zorder=i + 0.5))
    ax.set_xlim(xs[0], xs[-1]); ax.set_ylim(ys[0] - 150_000, ys[-1] + z.max() * scale * 0.45)
    ax.axis("off")
    ax.text(0.5, 0.04, "INDIA  &  THE HIMALAYA", transform=ax.transAxes, color="#f2efe6",
            ha="center", fontsize=22, family="Inter Display", weight="bold", zorder=1e4)
    ax.text(0.5, 0.015, "ridgeline elevation · ETOPO1", transform=ax.transAxes, color="#8a877f", ha="center", fontsize=9, zorder=1e4)
    fig.savefig(OUT / "terrain_ridgeline.png", bbox_inches="tight", facecolor=bg); plt.close(fig)

# ---------- 2. Hillshade + rings + distance ----------
def hillshade():
    xs, ys, z = grid(5_000)
    land = LinearSegmentedColormap.from_list("land", ["#2f5d50", "#7a9a5a", "#c9b77d", "#a8754e", "#f4f1ea"])
    sea = LinearSegmentedColormap.from_list("sea", ["#0b1f3a", "#1d4e7a", "#5a8fbf"])
    ls = LightSource(azdeg=315, altdeg=40)
    zl = np.where(z > 0, z, 0); zs = np.where(z <= 0, z, 0)
    rgb_land = ls.shade(zl, cmap=land, vert_exag=0.06, dx=5000, dy=5000, blend_mode="soft", vmin=0, vmax=6000)
    rgb_sea = sea((zs + 6000) / 6000)[..., :3]
    rgb = np.where((z > 0)[..., None], rgb_land[..., :3], rgb_sea)
    fig, ax = plt.subplots(figsize=(10, 10), dpi=150)
    ax.imshow(rgb, origin="lower", extent=(xs[0], xs[-1], ys[0], ys[-1]), interpolation="bilinear")
    for km, g in rings_m([150, 300, 500])[::-1]:
        for xy in boundary_xy(g):
            ax.plot(*xy.T, color="white", lw=1.1, ls=(0, (5, 3)), alpha=0.9)
        lp = shapely.ops.nearest_points(g.boundary, Point(xs[0], ys[0]))[0]
        ax.text(lp.x, lp.y, f"{km} km", color="white", fontsize=9, weight="semibold", ha="center",
                path_effects=[pe.withStroke(linewidth=3, foreground="#00000088")])
    for xy in boundary_xy(india_m):
        ax.plot(*xy.T, color="#ffd166", lw=1.4)
    pts = np.array([FWD.transform(*p) for p in [DEL, *geod.npts(*DEL, *BOM, 64), BOM]])
    ax.plot(*pts.T, color="#ff4d6d", lw=2.2, path_effects=[pe.withStroke(linewidth=5, foreground="#00000066")])
    d = geod.inv(*DEL, *BOM)[2] / 1000
    m = pts[len(pts) // 2]
    ax.text(m[0] + 50_000, m[1], f"{d:,.0f} km", color="white", fontsize=11, weight="bold",
            path_effects=[pe.withStroke(linewidth=3, foreground="#000000aa")])
    ax.set_xlim(xs[0], xs[-1]); ax.set_ylim(ys[0], ys[-1]); ax.axis("off")
    ax.set_title("India · shaded relief with border rings", loc="left", fontsize=18, family="Inter Display", weight="bold")
    fig.savefig(OUT / "terrain_hillshade_rings.png", bbox_inches="tight"); plt.close(fig)

# ---------- 3. Tilted 3D ----------
def tilted3d():
    xs, ys, z = grid(12_000)
    X, Y = np.meshgrid(xs, ys)
    zl = np.clip(z, -200, None)
    cmap = LinearSegmentedColormap.from_list("t", ["#14324a", "#1f6f6b", "#7fa35a", "#d8c37a", "#b07a4f", "#ffffff"])
    ls = LightSource(azdeg=300, altdeg=35)
    cmap = LinearSegmentedColormap.from_list("t", ["#2e6b4f", "#7fa35a", "#d8c37a", "#b07a4f", "#ffffff"])
    rgb = ls.shade(np.clip(zl, 0, None), cmap=cmap, vert_exag=0.05, dx=12000, dy=12000, blend_mode="soft", vmin=0, vmax=6000)
    rgb[zl <= 0] = (0.08, 0.17, 0.27, 1.0)          # flat navy sea, so lowland plains read as land
    bg = "#0b1020"
    fig = plt.figure(figsize=(12, 9), dpi=150); fig.patch.set_facecolor(bg)
    fig.subplots_adjust(0, 0, 1, 1)
    ax = fig.add_subplot(projection="3d", computed_zorder=False); ax.set_facecolor(bg)
    exag = 25
    ax.plot_surface(X, Y, zl * exag, facecolors=rgb, rstride=1, cstride=1, linewidth=0, antialiased=False, shade=False)
    for km, g in rings_m([250, 500]):
        for xy in boundary_xy(g):
            xy = xy[::3]
            lo, la = INV.transform(xy[:, 0], xy[:, 1])
            ax.plot(xy[:, 0], xy[:, 1], np.clip(sample(lo, la), 0, None) * exag + 40_000, color="#ff9f1c", lw=1.0)
    for xy in boundary_xy(india_m):
        xy = xy[::2]; lo, la = INV.transform(xy[:, 0], xy[:, 1])
        ax.plot(xy[:, 0], xy[:, 1], np.clip(sample(lo, la), 0, None) * exag + 40_000, color="#ffd166", lw=1.3)
    ax.view_init(elev=42, azim=-90)   # looking north from the south
    ax.set_box_aspect((np.ptp(xs), np.ptp(ys), 0.12 * np.ptp(ys)), zoom=1.45)
    ax.set_axis_off()
    fig.text(0.06, 0.9, "India · tilted relief", color="white", fontsize=20, family="Inter Display", weight="bold")
    fig.text(0.06, 0.865, "25× vertical exaggeration · rings at 250 / 500 km", color="#9aa3b8", fontsize=10)
    fig.savefig(OUT / "terrain_tilted3d.png", facecolor=bg); plt.close(fig)

if __name__ == "__main__":
    ridgeline(); hillshade(); tilted3d()
    print("wrote", *sorted(p.name for p in OUT.glob("terrain_*.png")))
