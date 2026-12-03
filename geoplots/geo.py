"""Geodesy and projections.

Rules this module follows:
* Distances and bearings come from ``pyproj.Geod(ellps="WGS84")``; never Euclidean lon/lat.
* Arcs come from ``Geod.npts`` and are split at the antimeridian when drawn in lon/lat.
* Border buffers are computed in metres in an azimuthal equidistant (AEQD) projection centred
  on the country, or piecewise in local AEQD tiles with ``accurate=True``.
* Geometry transforms use ``shapely.transform(..., interleaved=False)``.
"""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import shapely
from pyproj import CRS, Geod, Transformer
from shapely.geometry import (GeometryCollection, LineString, MultiLineString, MultiPolygon, Point,
                              Polygon, box)
from shapely.ops import nearest_points, unary_union

GEOD = Geod(ellps="WGS84")
R_EARTH = 6_371_008.8
LARGE_COUNTRIES = {"RUS", "CAN", "USA", "CHN", "BRA", "AUS"}


# ---------------------------------------------------------------- distances & arcs
@dataclass
class Measure:
    km: float
    azimuth: float        # initial bearing, degrees 0..360 clockwise from north
    back_azimuth: float

    @property
    def mi(self) -> float:
        return self.km / 1.609344


def measure(a, b) -> Measure:
    """Geodesic distance a→b, points given as (lon, lat)."""
    az, baz, d = GEOD.inv(a[0], a[1], b[0], b[1])
    return Measure(d / 1000.0, az % 360.0, baz % 360.0)


def arc(a, b, n: int = 96) -> np.ndarray:
    """Geodesic arc as an (N, 2) lon/lat array, longitudes unwrapped (continuous, may exceed ±180)."""
    n = int(min(128, max(64, n)))
    pts = np.array([a, *GEOD.npts(a[0], a[1], b[0], b[1], n), b], dtype=float)
    pts[:, 0] = unwrap_lons(pts[:, 0])
    return pts


def unwrap_lons(lons) -> np.ndarray:
    return np.rad2deg(np.unwrap(np.deg2rad(np.asarray(lons, float))))


def split_antimeridian(coords) -> list[np.ndarray]:
    """Split a lon/lat polyline wherever it crosses ±180, interpolating the crossing latitude."""
    c = np.asarray(coords, float).copy()
    c[:, 0] = unwrap_lons(c[:, 0])
    parts, cur = [], [c[0]]
    for p, q in zip(c[:-1], c[1:]):
        kp, kq = math.floor((p[0] + 180) / 360), math.floor((q[0] + 180) / 360)
        if kp != kq:
            edge = 180 + 360 * min(kp, kq)            # unwrapped meridian being crossed
            t = (edge - p[0]) / (q[0] - p[0])
            lat = p[1] + t * (q[1] - p[1])
            cur.append([edge, lat])
            parts.append(np.array(cur))
            cur = [[edge, lat], q]
        else:
            cur.append(q)
    parts.append(np.array(cur))
    out = []
    for part in parts:
        part = np.array(part, float)
        k = math.floor((np.mean(part[:, 0]) + 180) / 360)
        part[:, 0] -= 360 * k
        out.append(part)
    return [p for p in out if len(p) >= 2]


def angular_distance(lon0, lat0, lons, lats) -> np.ndarray:
    """Great-circle angle (degrees) from (lon0, lat0) to arrays of points (sphere)."""
    p0, l0 = np.deg2rad(lat0), np.deg2rad(lon0)
    p, l = np.deg2rad(np.asarray(lats, float)), np.deg2rad(np.asarray(lons, float))
    c = np.sin(p0) * np.sin(p) + np.cos(p0) * np.cos(p) * np.cos(l - l0)
    return np.rad2deg(np.arccos(np.clip(c, -1, 1)))


# ---------------------------------------------------------------- transforms
@lru_cache(maxsize=256)
def aeqd(lon: float, lat: float) -> CRS:
    return CRS.from_proj4(f"+proj=aeqd +lat_0={lat:.6f} +lon_0={lon:.6f} +datum=WGS84 +units=m +no_defs")


@lru_cache(maxsize=256)
def transformer(src, dst) -> Transformer:
    return Transformer.from_crs(src, dst, always_xy=True)


def tx(geom, t: Transformer):
    """Apply a pyproj transformer to a shapely geometry."""
    return shapely.transform(geom, lambda x, y: t.transform(x, y), interleaved=False)


def to_aeqd(geom, crs: CRS):
    return tx(geom, transformer(4326, crs))


def iter_polys(geom):
    if geom is None or geom.is_empty:
        return
    if isinstance(geom, Polygon):
        yield geom
    elif hasattr(geom, "geoms"):
        for g in geom.geoms:
            yield from iter_polys(g)


def iter_lines(geom):
    if geom is None or geom.is_empty:
        return
    if isinstance(geom, LineString):
        yield geom
    elif isinstance(geom, Polygon):
        yield geom.exterior
        yield from geom.interiors
    elif hasattr(geom, "geoms"):
        for g in geom.geoms:
            yield from iter_lines(g)


def polygonal(geom):
    """Keep only the polygonal part of a geometry (after intersections)."""
    polys = list(iter_polys(geom))
    if not polys:
        return Polygon()
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


def lineal(geom):
    lines = [l for l in iter_lines_only(geom)]
    if not lines:
        return LineString()
    return lines[0] if len(lines) == 1 else MultiLineString(lines)


def iter_lines_only(geom):
    if geom is None or geom.is_empty:
        return
    if isinstance(geom, LineString):
        yield LineString(geom.coords)
    elif hasattr(geom, "geoms"):
        for g in geom.geoms:
            yield from iter_lines_only(g)


def window(geom, lon_0: float, lat_clip: float | None = None):
    """Cut a lon/lat geometry into the longitude window [lon_0-180, lon_0+180].

    Works on geometries whose longitudes are unwrapped (beyond ±180) as well as on Natural Earth
    data split at ±180. Pieces outside the window are shifted by multiples of 360°.
    """
    if geom is None or geom.is_empty:
        return geom
    x0, _, x1, _ = geom.bounds
    lo, hi = lon_0 - 180, lon_0 + 180
    if lo <= x0 and x1 <= hi and lat_clip is None:
        return geom
    ymin, ymax = (-lat_clip, lat_clip) if lat_clip else (-90.0, 90.0)
    pieces = []
    kmin = math.floor((x0 - lo) / 360) - 1
    kmax = math.floor((x1 - lo) / 360) + 1
    for k in range(kmin, kmax + 1):
        b = box(lo + 360 * k, ymin, hi + 360 * k, ymax)
        part = geom.intersection(b)
        if part.is_empty:
            continue
        pieces.append(shapely.transform(part, lambda c, k=k: c - [360 * k, 0]))
    if not pieces:
        return GeometryCollection()
    if geom.geom_type.endswith("Polygon"):
        return polygonal(unary_union([polygonal(p) for p in pieces]))
    if "Line" in geom.geom_type:
        return lineal(GeometryCollection(pieces))
    return unary_union(pieces)


def unwrap_geom(geom):
    """Make every ring/line of a lon/lat geometry longitude-continuous (for AEQD → lon/lat results)."""
    def fix(coords):
        c = np.asarray(coords, float)
        if len(c):
            c[:, 0] = unwrap_lons(c[:, 0])
        return c
    if isinstance(geom, Polygon):
        if geom.is_empty:
            return geom
        return Polygon(fix(geom.exterior.coords), [fix(r.coords) for r in geom.interiors])
    if isinstance(geom, LineString):
        return LineString(fix(geom.coords))
    if hasattr(geom, "geoms"):
        parts = [unwrap_geom(g) for g in geom.geoms]
        if all(isinstance(p, Polygon) for p in parts):
            return MultiPolygon([p for p in parts if not p.is_empty])
        if all(isinstance(p, LineString) for p in parts):
            return MultiLineString(parts)
        return GeometryCollection(parts)
    return geom


def aeqd_to_lonlat(geom_m, crs: CRS, lon_0: float, densify_m: float = 15_000):
    """Convert an AEQD geometry to lon/lat, unwrapped and cut into the window around lon_0."""
    if geom_m is None or geom_m.is_empty:
        return geom_m
    g = shapely.segmentize(geom_m, densify_m)
    g = tx(g, transformer(crs, 4326))
    g = unwrap_geom(g)
    if g.geom_type.endswith("Polygon"):
        # A ring that circles a pole does not close after unwrapping; drop such rings with a warning.
        polys = []
        for p in iter_polys(g):
            ext = np.asarray(p.exterior.coords)
            if abs(ext[0, 0] - ext[-1, 0]) > 1:
                warnings.warn("A ring encloses a pole and cannot be shown in lon/lat; it was skipped.")
                continue
            polys.append(shapely.make_valid(p))
        g = polygonal(unary_union(polys)) if polys else Polygon()
    return window(g, lon_0)


def country_center(geom) -> tuple[float, float]:
    """Centroid of a lon/lat (multi)polygon that works across the antimeridian."""
    polys = list(iter_polys(geom))
    crosses = any(p.bounds[0] < -170 for p in polys) and any(p.bounds[2] > 170 for p in polys)
    if crosses:
        shifted = [shapely.transform(p, lambda c: c + [360, 0]) if p.centroid.x < 0 else p for p in polys]
        c = unary_union(shifted).centroid
        lon = ((c.x + 180) % 360) - 180
        return lon, c.y
    # Area-weighted centroid in an equal-area-ish way: use a first-guess AEQD then refine.
    c0 = geom.centroid
    m = to_aeqd(geom, aeqd(c0.x, c0.y))
    cm = m.centroid
    lon, lat = transformer(aeqd(c0.x, c0.y), 4326).transform(cm.x, cm.y)
    return float(lon), float(lat)


# ---------------------------------------------------------------- border model
@dataclass
class Ring:
    km: float
    direction: str                 # "out" or "in"
    area: object                   # polygon in model AEQD metres (region within km of the border)
    outline: object                # line geometry in AEQD metres (the ring itself)
    band: object                   # polygon: this ring minus the previous one
    pct_remaining: float | None = None   # inward rings: % of country area farther than km


@dataclass
class BorderModel:
    """A country and 'its border', ready for buffering, in an AEQD centred on the country."""
    country: object                # data.Country
    border: str = "full"           # full | land | coast
    parts: str = "all"             # all | mainland
    accurate: bool = False
    lon0: float = 0.0
    lat0: float = 0.0
    crs: CRS = None
    poly_m: object = None          # full country polygon (metres)
    ring_poly_m: object = None     # polygon used for rings (mainland or all)
    border_m: object = None        # border lines (metres), for land/coast or polygon edge
    warnings: list = field(default_factory=list)

    @classmethod
    def build(cls, country, border="full", parts="all", accurate=False, land_lines=None):
        border = (border or "full").lower()
        parts = (parts or "all").lower()
        if border not in ("full", "land", "coast"):
            raise ValueError("border must be full, land or coast")
        if parts not in ("all", "mainland"):
            raise ValueError("parts must be all or mainland")
        lon0, lat0 = country_center(country.geom)
        crs = aeqd(round(lon0, 4), round(lat0, 4))
        poly_m = shapely.make_valid(to_aeqd(country.geom, crs))
        poly_m = polygonal(poly_m)
        x0, _, x1, _ = country.geom.bounds
        if x0 < -179.9 and x1 > 179.9:
            # Natural Earth splits polygons at ±180. In AEQD the halves touch again: fuse them so
            # the cut is not treated as a border (a 50 m close/open leaves real edges untouched).
            poly_m = polygonal(unary_union([p.buffer(50, quad_segs=2) for p in iter_polys(poly_m)]).buffer(-50, quad_segs=2))
        if parts == "mainland":
            ring_poly = max(iter_polys(poly_m), key=lambda p: p.area)
        else:
            ring_poly = poly_m
        m = cls(country=country, border=border, parts=parts, accurate=accurate, lon0=lon0, lat0=lat0,
                crs=crs, poly_m=poly_m, ring_poly_m=ring_poly)
        m.border_m = m._border_lines(land_lines)
        if border == "land" and m.border_m.is_empty:
            m.warnings.append(f"{country.name} has no land borders; using the full outline.")
            m.border = "full"
            m.border_m = lineal(ring_poly.boundary)
        r = m.max_radius_km()
        if not accurate and (country.code in LARGE_COUNTRIES or r > 2500):
            m.warnings.append(
                f"{country.name} is large (border reaches {r:,.0f} km from the projection centre); "
                "AEQD buffers distort far from the centre. Use --accurate for piecewise local buffers.")
        return m

    # --- border geometry -------------------------------------------------
    def _land_border_m(self, land_lines):
        """Land boundary lines that run along this country's outline (metres)."""
        tol = 3_000
        edge = self.ring_poly_m.boundary
        zone = edge.buffer(tol)
        if land_lines is not None:
            lines_m = []
            env = self.ring_poly_m.buffer(50_000)
            lon0 = self.lon0
            for _, g in land_lines:
                g = window(g, lon0)
                if g.is_empty:
                    continue
                gm = to_aeqd(g, self.crs)
                if not gm.intersects(env):
                    continue
                inter = gm.intersection(zone)
                if not inter.is_empty and inter.length > 2.5 * tol:
                    lines_m.append(inter)
            got = lineal(unary_union(lines_m)) if lines_m else LineString()
            if not got.is_empty:
                return shapely.line_merge(got) if isinstance(got, MultiLineString) else got
        # Fall back to edges shared with neighbouring polygons (works for any POV file).
        from . import data
        others = []
        env = self.ring_poly_m.buffer(20_000)
        for p, g in data.load_countries(self.country.scale, self.country.pov):
            if p["ADM0_A3"] == self.country.code:
                continue
            g = window(g, self.lon0)
            if g.is_empty:
                continue
            gm = to_aeqd(g, self.crs)
            if gm.intersects(env):
                others.append(shapely.make_valid(gm))
        if not others:
            return LineString()
        shared = edge.intersection(unary_union(others).buffer(tol))
        return lineal(shared)

    def _border_lines(self, land_lines):
        edge = lineal(self.ring_poly_m.boundary)
        if self.border == "full":
            return edge
        land = self._land_border_m(land_lines)
        if self.border == "land":
            return land
        if land.is_empty:
            return edge
        return lineal(edge.difference(land.buffer(3_000)))

    def max_radius_km(self) -> float:
        xy = np.concatenate([np.asarray(l.coords) for l in iter_lines(self.ring_poly_m)])
        return float(np.hypot(xy[:, 0], xy[:, 1]).max() / 1000)

    # --- buffering -------------------------------------------------------
    def _zone(self, d_m: float):
        """Region within d metres of the border (polygon, metres)."""
        if self.border == "full":
            base = self.ring_poly_m.boundary
        else:
            base = self.border_m
        if self.accurate:
            return self._accurate_zone(base, d_m)
        return base.buffer(d_m, quad_segs=24)

    def _accurate_zone(self, lines_m, d_m: float):
        """Buffer piecewise in local AEQD projections centred on tiles of the border, then union."""
        lines_m = shapely.segmentize(lines_m, 5_000)
        tile = max(200_000.0, 2 * d_m)
        pieces = []
        to_ll = transformer(self.crs, 4326)
        for line in iter_lines_only(lines_m):
            n = max(1, int(math.ceil(line.length / tile)))
            for i in range(n):
                seg = shapely.ops.substring(line, i * line.length / n, (i + 1) * line.length / n)
                if seg.is_empty or seg.length == 0:
                    continue
                mid = seg.interpolate(0.5, normalized=True)
                lon, lat = to_ll.transform(mid.x, mid.y)
                local = aeqd(round(lon, 4), round(lat, 4))
                seg_local = tx(seg, transformer(self.crs, local))
                buf = seg_local.buffer(d_m, quad_segs=16)
                buf = shapely.segmentize(buf, max(2_000, d_m / 24))
                pieces.append(shapely.make_valid(tx(buf, transformer(local, self.crs))))
        return unary_union(pieces) if pieces else Polygon()

    def outward(self, km: float):
        """Area within km of the border on the outside, including the country (metres)."""
        d = km * 1000
        if self.border == "full":
            if self.accurate:
                return polygonal(unary_union([self.ring_poly_m, self._zone(d)]))
            return self.ring_poly_m.buffer(d, quad_segs=24)
        return polygonal(unary_union([self.ring_poly_m, self._zone(d)]))

    def inward(self, km: float):
        """Part of the country farther than km from the border (metres)."""
        d = km * 1000
        if self.border == "full" and not self.accurate:
            return polygonal(self.ring_poly_m.buffer(-d, quad_segs=24))
        return polygonal(self.ring_poly_m.difference(self._zone(d)))

    def rings(self, out_km=(), in_km=()) -> list[Ring]:
        rings: list[Ring] = []
        prev = self.ring_poly_m
        for km in sorted(out_km):
            a = self.outward(km)
            if self.border == "full":
                outline = lineal(a.boundary)
            else:
                outline = lineal(self._zone(km * 1000).boundary.difference(self.ring_poly_m))
            rings.append(Ring(km, "out", a, outline, polygonal(a.difference(prev))))
            prev = a
        total = self.ring_poly_m.area
        prev = self.ring_poly_m
        for km in sorted(in_km):
            a = self.inward(km)
            pct = 100.0 * a.area / total if total else 0.0
            rings.append(Ring(km, "in", a, lineal(a.boundary), polygonal(prev.difference(a)), pct))
            prev = a
        return rings

    # --- point to border -------------------------------------------------
    def border_lonlat(self):
        return aeqd_to_lonlat(self.border_m if self.border != "full" else lineal(self.ring_poly_m.boundary),
                              self.crs, self.lon0, densify_m=5_000)

    def distance_to_border(self, lon: float, lat: float) -> "BorderDistance":
        return distance_to_border(self, lon, lat)


@dataclass
class BorderDistance:
    lon: float
    lat: float
    km: float
    inside: bool
    nearest_lon: float
    nearest_lat: float
    azimuth: float               # bearing from the point to the nearest border point
    check_km: float              # Geod.inv check of the same pair

    def describe(self, country_name: str) -> str:
        where = "inside" if self.inside else "outside"
        return (f"({self.lat:.4f}, {self.lon:.4f}) is {where} {country_name}, "
                f"{self.km:,.1f} km from the nearest border point at "
                f"({self.nearest_lat:.4f}, {self.nearest_lon:.4f}), bearing {self.azimuth:.0f}°.")


def distance_to_border(model: BorderModel, lon: float, lat: float) -> BorderDistance:
    """Nearest border point to (lon, lat).

    Found with ``nearest_points`` in the model AEQD, then refined in an AEQD centred on the query
    point (where distances from the point are exact), and verified with ``Geod.inv``.
    """
    lines = model.border_m if model.border != "full" else lineal(model.ring_poly_m.boundary)
    pt_m = Point(transformer(4326, model.crs).transform(lon, lat))
    inside = model.poly_m.contains(pt_m)
    lines = shapely.segmentize(lines, 2_000)
    # local refinement: AEQD centred on the query point
    local = aeqd(round(lon, 6), round(lat, 6))
    loc_lines = tx(lines, transformer(model.crs, local))
    np_local = nearest_points(loc_lines, Point(0, 0))[0]
    nlon, nlat = transformer(local, 4326).transform(np_local.x, np_local.y)
    az, _, d = GEOD.inv(lon, lat, nlon, nlat)
    # independent check from the model projection
    np_model = nearest_points(lines, pt_m)[0]
    clon, clat = transformer(model.crs, 4326).transform(np_model.x, np_model.y)
    check = GEOD.inv(lon, lat, clon, clat)[2] / 1000
    return BorderDistance(lon, lat, d / 1000, inside, float(nlon), float(nlat), az % 360, check)


# ---------------------------------------------------------------- display projections
PROJECTIONS = ("auto", "aeqd", "lambert", "orthographic", "mercator", "robinson")


@dataclass
class Display:
    """The map projection used for drawing. Geometry goes in as lon/lat and comes out in metres."""
    kind: str                       # aeqd | lambert | orthographic | mercator | robinson
    lon0: float
    lat0: float
    crs: CRS = None
    lat_1: float = 0.0
    lat_2: float = 0.0
    view_deg: float = 60.0          # angular radius of interest (for culling far geometry)

    def __post_init__(self):
        k = self.kind
        if k in ("aeqd", "orthographic"):
            self.crs = aeqd(round(self.lon0, 4), round(self.lat0, 4))
        elif k == "lambert":
            self.crs = CRS.from_proj4(f"+proj=lcc +lat_0={self.lat0} +lon_0={self.lon0} +lat_1={self.lat_1} "
                                      f"+lat_2={self.lat_2} +datum=WGS84 +units=m +no_defs")
        elif k == "mercator":
            self.crs = CRS.from_proj4(f"+proj=merc +lon_0={self.lon0} +datum=WGS84 +units=m +no_defs")
        elif k == "robinson":
            self.crs = CRS.from_proj4(f"+proj=robin +lon_0={self.lon0} +datum=WGS84 +units=m +no_defs")
        else:
            raise ValueError(f"Unknown projection {k!r}; choose from {', '.join(PROJECTIONS)}")

    @property
    def is_global(self) -> bool:
        return self.kind in ("mercator", "robinson", "lambert")

    # --- points ------------------------------------------------------------
    def fwd(self, lon, lat):
        lon = np.asarray(lon, float); lat = np.asarray(lat, float)
        if self.kind == "mercator":
            lat = np.clip(lat, -85, 85)
        if self.is_global:
            lon = ((lon - self.lon0 + 180) % 360) - 180 + self.lon0
            lon = np.clip(lon, self.lon0 - 180 + 1e-6, self.lon0 + 180 - 1e-6)
        x, y = transformer(4326, self.crs).transform(lon, lat)
        x, y = np.asarray(x, float), np.asarray(y, float)
        if self.kind == "orthographic":
            x, y = _aeqd_to_ortho(x, y)
        return x, y

    def inv(self, x, y):
        x = np.asarray(x, float); y = np.asarray(y, float)
        if self.kind == "orthographic":
            x, y = _ortho_to_aeqd(x, y)
        lon, lat = transformer(self.crs, 4326).transform(x, y)
        return np.asarray(lon, float), np.asarray(lat, float)

    def fwd_xy(self, coords) -> np.ndarray:
        c = np.asarray(coords, float)
        x, y = self.fwd(c[:, 0], c[:, 1])
        return np.c_[x, y]

    # --- geometries ----------------------------------------------------------
    def project(self, geom):
        """Project a lon/lat geometry (Natural Earth or unwrapped) to display metres."""
        if geom is None or geom.is_empty:
            return geom
        if self.is_global:
            lat_clip = 85.0 if self.kind == "mercator" else (None if self.kind == "robinson" else 84.0)
            g = window(geom, self.lon0, lat_clip=lat_clip)
            # keep vertices strictly inside the seam: proj maps lon0±180 to either edge
            eps = 1e-6
            g = g.intersection(box(self.lon0 - 180 + eps, -90, self.lon0 + 180 - eps, 90))
            if self.kind == "lambert":
                g = g.intersection(box(self.lon0 - 179.9, -80 if self.lat0 > 0 else -89,
                                       self.lon0 + 179.9, 89 if self.lat0 > 0 else 80))
            if g.is_empty:
                return g
            g = shapely.segmentize(g, 1.0) if self.kind == "lambert" else g
            return _clean(tx(g, transformer(4326, self.crs)))
        # azimuthal: cull parts far from the centre (they explode near the antipode)
        limit = 92.0 if self.kind == "orthographic" else min(170.0, self.view_deg + 40)
        parts = []
        for part in _parts(geom):
            xy = _coords(part)
            if len(xy) == 0:
                continue
            dist = angular_distance(self.lon0, self.lat0, xy[:, 0], xy[:, 1])
            if dist.min() > limit:
                continue
            if dist.max() > 175:
                continue                      # touches the antipode: unsafe in AEQD
            parts.append(part)
        if not parts:
            return GeometryCollection()
        g = unary_union(parts) if len(parts) > 1 else parts[0]
        g = shapely.segmentize(g, 2.0) if self.kind == "orthographic" else g
        gm = _clean(tx(g, transformer(4326, self.crs)))
        if self.kind == "orthographic":
            disk = Point(0, 0).buffer(R_EARTH * math.pi / 2 * 0.9995, quad_segs=128)
            gm = gm.intersection(disk) if gm.geom_type != "Point" else gm
            gm = shapely.transform(gm, lambda c: np.c_[_aeqd_to_ortho(c[:, 0], c[:, 1])])
            gm = _clean(gm)              # squashing near the horizon can create self-touching rings
        return gm

    def project_lines(self, coords_ll) -> list[np.ndarray]:
        """Project a lon/lat polyline, splitting where the projection has a seam."""
        coords_ll = np.asarray(coords_ll, float)
        if self.is_global:
            # split at the seam meridian lon0±180
            shifted = coords_ll.copy(); shifted[:, 0] = shifted[:, 0] - self.lon0
            pieces = split_antimeridian(shifted)
            out = []
            for p in pieces:
                p = p.copy(); p[:, 0] += self.lon0
                out.append(self.fwd_xy(p))
            return out
        if self.kind == "orthographic":
            d = angular_distance(self.lon0, self.lat0, coords_ll[:, 0], coords_ll[:, 1])
            vis = d < 90
            out, cur = [], []
            for ok, c in zip(vis, coords_ll):
                if ok:
                    cur.append(c)
                elif cur:
                    out.append(np.array(cur)); cur = []
            if cur:
                out.append(np.array(cur))
            return [self.fwd_xy(p) for p in out if len(p) > 1]
        return [self.fwd_xy(coords_ll)]


def _aeqd_to_ortho(x, y):
    rho = np.hypot(x, y)
    c = rho / R_EARTH
    with np.errstate(invalid="ignore", divide="ignore"):
        s = np.where(rho > 0, R_EARTH * np.sin(np.minimum(c, math.pi / 2)) / np.where(rho > 0, rho, 1), 1.0)
    s = np.where(c > math.pi / 2 + 1e-9, np.nan, s)
    return x * s, y * s


def _ortho_to_aeqd(x, y):
    r = np.hypot(x, y)
    with np.errstate(invalid="ignore", divide="ignore"):
        c = np.arcsin(np.clip(r / R_EARTH, 0, 1))
        s = np.where(r > 0, c * R_EARTH / np.where(r > 0, r, 1), 1.0)
    s = np.where(r > R_EARTH, np.nan, s)
    return x * s, y * s


def _parts(geom):
    if hasattr(geom, "geoms"):
        for g in geom.geoms:
            yield from _parts(g)
    else:
        yield geom


def _coords(g) -> np.ndarray:
    if isinstance(g, Polygon):
        return np.asarray(g.exterior.coords)
    if hasattr(g, "coords"):
        return np.asarray(g.coords)
    return np.empty((0, 2))


def _clean(g):
    if g.is_empty:
        return g
    if g.geom_type in ("Polygon", "MultiPolygon") and not g.is_valid:
        g = polygonal(shapely.make_valid(g))
    return g


def choose_display(kind: str, lon0: float, lat0: float, radius_km: float, lats=None) -> Display:
    """Pick a display projection. ``auto``: AEQD up to ~7,000 km radius, Robinson beyond."""
    kind = (kind or "auto").lower()
    if kind in ("ortho", "orthographic"):
        kind = "orthographic"
    if kind == "lcc":
        kind = "lambert"
    if kind == "auto":
        kind = "aeqd" if radius_km < 7_000 else "robinson"
    view_deg = radius_km / 111.2
    if kind == "lambert":
        lats = np.asarray(lats if lats is not None else [lat0 - 5, lat0 + 5])
        lo, hi = float(np.min(lats)), float(np.max(lats))
        span = hi - lo
        return Display(kind, lon0, lat0, lat_1=lo + span / 6, lat_2=hi - span / 6, view_deg=view_deg)
    if kind in ("robinson", "mercator"):
        lon0 = 0.0 if radius_km > 12_000 else round(lon0 / 10) * 10
        return Display(kind, lon0, 0.0, view_deg=view_deg)
    return Display(kind, lon0, lat0, view_deg=view_deg)


def scale_for_extent(width_km: float) -> str:
    if width_km < 1_500:
        return "10m"
    if width_km < 7_000:
        return "50m"
    return "110m"


def geodesic_area_km2(geom_ll) -> float:
    return abs(GEOD.geometry_area_perimeter(geom_ll)[0]) / 1e6
