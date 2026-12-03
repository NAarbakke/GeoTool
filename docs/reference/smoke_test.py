"""Reference smoke test (verified offline, Python 3.12). Usage: python reference/smoke_test.py . out.png
: border rings + geodesic distance, dark style, fully offline."""
import json, sys
from pathlib import Path
import numpy as np
from shapely.geometry import shape, Point, LineString
import shapely
from shapely.ops import unary_union, nearest_points
from pyproj import CRS, Transformer, Geod
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.collections import PatchCollection
from matplotlib.patches import PathPatch
from matplotlib.path import Path as MPath

ROOT = Path(sys.argv[1])
for f in (ROOT / "vendor/fonts").glob("*.ttf"):
    fm.fontManager.addfont(str(f))
plt.rcParams["font.family"] = "Inter"

def load(scale, layer):
    return json.loads((ROOT / f"data/naturalearth/{scale}/{layer}.geojson").read_text())["features"]

countries = load("50m", "admin_0_countries")
india = unary_union([shape(f["geometry"]) for f in countries if f["properties"]["ADM0_A3"] == "IND"])
c = india.centroid
aeqd = CRS.from_proj4(f"+proj=aeqd +lat_0={c.y} +lon_0={c.x} +datum=WGS84 +units=m")
_fwd = Transformer.from_crs(4326, aeqd, always_xy=True)
_inv = Transformer.from_crs(aeqd, 4326, always_xy=True)
fwd = _fwd.transform
def transform(fn, geom):  # shapely 2.2+: shapely.ops.transform is deprecated
    return shapely.transform(geom, lambda x, y: fn(x, y), interleaved=False)
india_m = transform(fwd, india)

def patch(geom, **kw):
    polys = getattr(geom, "geoms", [geom])
    verts, codes = [], []
    for p in polys:
        for ring in [p.exterior, *p.interiors]:
            xy = np.asarray(ring.coords)
            verts += xy.tolist(); codes += [MPath.MOVETO] + [MPath.LINETO] * (len(xy) - 2) + [MPath.CLOSEPOLY]
    return PathPatch(MPath(verts, codes), **kw)

fig, ax = plt.subplots(figsize=(10, 10), dpi=110)
fig.patch.set_facecolor("#0b1020"); ax.set_facecolor("#0b1020")
view = india_m.buffer(900_000).envelope
clip = transform(_inv.transform, view.buffer(500_000))
for f in countries:
    g = shape(f["geometry"])
    if not g.intersects(clip): continue
    g = transform(fwd, g.intersection(clip))
    if g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon"): continue
    ax.add_patch(patch(g, fc="#151c33", ec="#2a3557", lw=0.5))

rings = [100, 250, 500, 750]
cmap = plt.get_cmap("plasma")
for i, km in reversed(list(enumerate(rings))):
    col = cmap(0.15 + 0.7 * i / (len(rings) - 1))
    band = india_m.buffer(km * 1000, quad_segs=32).difference(india_m.buffer(rings[i-1]*1000 if i else 0))
    ax.add_patch(patch(band, fc=(*col[:3], 0.10), ec="none"))
    ax.add_patch(patch(india_m.buffer(km * 1000, quad_segs=32), fc="none", ec=col, lw=1.2, ls=(0, (4, 3))))
    ring = india_m.buffer(km * 1000, quad_segs=32)
    lp = nearest_points(ring.boundary, Point(ring.bounds[0], ring.bounds[1]))[0]  # SW edge of ring
    ax.text(lp.x, lp.y, f"{km} km", bbox=dict(fc="#0b1020", ec="none", pad=1.5), color=col, fontsize=9, ha="center", va="center", weight="semibold")
ax.add_patch(patch(india_m, fc="#22305a", ec="#9fb3ff", lw=1.4))

geod = Geod(ellps="WGS84")
a, b = (77.21, 28.61), (72.88, 19.08)  # Delhi, Mumbai
dist = geod.inv(*a, *b)[2] / 1000
pts = [a, *geod.npts(*a, *b, 64), b]
xy = np.array([fwd(*p) for p in pts])
for w, al in [(8, .08), (4, .2), (1.6, 1)]:
    ax.plot(xy[:, 0], xy[:, 1], color="#5ef2ff", lw=w, alpha=al, solid_capstyle="round")
ax.scatter(*xy[[0, -1]].T, s=40, color="#5ef2ff", zorder=5, edgecolor="white", lw=0.8)
m = xy[len(xy)//2]
ax.text(m[0]+40_000, m[1], f"{dist:,.0f} km", color="white", fontsize=11, weight="bold")

x0, y0, x1, y1 = view.bounds
ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal"); ax.axis("off")
ax.set_title("India · distance from border", color="white", fontsize=20, family="Inter Display", weight="bold", loc="left")
fig.savefig(sys.argv[2], bbox_inches="tight", facecolor=fig.get_facecolor())
print(f"Delhi–Mumbai geodesic: {dist:.1f} km")
