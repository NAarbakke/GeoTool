"""Build a renderer-independent scene from a Spec: resolved places, rings, arcs, basemap layers."""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
from shapely.ops import unary_union

from . import data, geo
from .spec import Spec


@dataclass
class PlacePoint:
    name: str
    lon: float
    lat: float
    xy: tuple = (0.0, 0.0)
    border: object = None            # geo.BorderDistance, when a country is set
    label: bool = True


@dataclass
class Arc:
    a: PlacePoint
    b: PlacePoint
    m: geo.Measure
    coords_ll: np.ndarray            # unwrapped lon/lat
    parts_xy: list                   # display coords, split at seams
    label: str = ""


@dataclass
class SceneRing:
    km: float
    direction: str
    band: object                     # display coords
    outline: object                  # display coords
    band_ll: object = None
    outline_ll: object = None
    pct_remaining: float | None = None
    color: tuple = None


@dataclass
class Scene:
    spec: Spec
    display: geo.Display
    view: tuple                      # xmin, ymin, xmax, ymax in display metres
    scale: str
    model: geo.BorderModel | None = None
    country_xy: object = None
    border_xy: object = None         # highlighted border (land/coast) in display coords
    rings: list = field(default_factory=list)
    points: list = field(default_factory=list)
    arcs: list = field(default_factory=list)
    layers: dict = field(default_factory=dict)        # name → list of (props, display geom)
    cities: list = field(default_factory=list)
    center_xy: tuple = (0.0, 0.0)
    lon0: float = 0.0
    warnings: list = field(default_factory=list)
    credits: list = field(default_factory=lambda: ["Data: Natural Earth"])

    @property
    def width_km(self) -> float:
        return (self.view[2] - self.view[0]) / 1000

    def ll(self, geom_m):
        """Model AEQD metres → lon/lat in the window around the scene centre."""
        return geo.aeqd_to_lonlat(geom_m, self.model.crs, self.lon0)


def resolve_point(p: dict) -> PlacePoint:
    if "lat" in p and "lon" in p:
        return PlacePoint(p.get("name", f"{p['lat']:.2f}, {p['lon']:.2f}"), float(p["lon"]), float(p["lat"]),
                          label=p.get("label", True))
    c = data.find_city(p["name"])
    return PlacePoint(p.get("label_text", p["name"]), c.lon, c.lat, label=p.get("label", True))


def _model_to_display(scene_model, display, geom_m, lon0):
    if geom_m is None or geom_m.is_empty:
        return geom_m
    if display.kind == "aeqd" and display.crs == scene_model.crs:
        return geom_m
    return display.project(geo.aeqd_to_lonlat(geom_m, scene_model.crs, lon0))


def build_scene(spec: Spec, size_in=None, for_web: bool = False) -> Scene:
    opts = spec.options
    warns: list[str] = []

    # --- places ------------------------------------------------------------
    named: dict[str, PlacePoint] = {}
    points: list[PlacePoint] = []
    for p in spec.points:
        pp = resolve_point(p)
        points.append(pp)
        named[p.get("name", pp.name).lower()] = pp

    def lookup(name) -> PlacePoint:
        if isinstance(name, (list, tuple)):
            return PlacePoint(f"{name[1]:.2f}, {name[0]:.2f}", float(name[0]), float(name[1]))
        key = str(name).lower()
        if key in named:
            return named[key]
        pp = resolve_point({"name": name})
        named[key] = pp
        points.append(pp)
        return pp

    arcs_raw = []
    for ln in spec.lines:
        a, b = lookup(ln["from"]), lookup(ln["to"])
        m = geo.measure((a.lon, a.lat), (b.lon, b.lat))
        coords = geo.arc((a.lon, a.lat), (b.lon, b.lat), n=int(ln.get("npts", 96)))
        lab = ln.get("label", "auto")
        if lab == "auto":
            lab = f"{m.km:,.0f} km · {m.azimuth:.0f}°"
        elif lab in (False, "none", ""):
            lab = ""
        arcs_raw.append((a, b, m, coords, lab))

    # --- country & border model -------------------------------------------
    model = None
    country = None
    cspec = spec.country
    pov = opts.get("pov", "auto")
    if cspec:
        q = cspec.get("code") or cspec.get("name")
        if not q:
            raise ValueError("[country] needs name or code")
        scale_for_lookup = spec.scale if spec.scale != "auto" else "50m"
        country = data.find_country(q, scale_for_lookup, pov=None if pov == "auto" else pov)
        land_lines = None
        if cspec.get("border") in ("land", "coast") and country.pov == "default":
            land_lines = data.load_layer(country.scale, "admin_0_boundary_lines_land")
        model = geo.BorderModel.build(country, cspec.get("border", "full"), cspec.get("parts", "all"),
                                      accurate=bool(cspec.get("accurate", opts.get("accurate"))),
                                      land_lines=land_lines)
        warns += model.warnings

    # --- extent & projection ------------------------------------------------
    all_ll = []
    max_out = max(cspec.get("rings_out_km", [0]) or [0]) if cspec else 0
    if model is not None:
        lon0, lat0 = model.lon0, model.lat0
        pad = max(max_out, float(opts.get("pad_km", 0) or 0))
        b = model.ring_poly_m.buffer(pad * 1000, quad_segs=4) if pad else model.poly_m
        if cspec.get("parts") == "mainland" or pad:
            b = unary_union([b, model.ring_poly_m])
        hull_m = b.convex_hull
        with warnings.catch_warnings():          # a hull around a pole has no lon/lat ring; the
            warnings.simplefilter("ignore")      # metre hull below still frames the view
            hull = geo.aeqd_to_lonlat(hull_m, model.crs, lon0, densify_m=50_000)
        for poly in geo.iter_polys(hull):
            all_ll.append(np.asarray(poly.exterior.coords))
        n_hull = len(all_ll)
        hull_xy = np.asarray(hull_m.exterior.coords)
    for a, bb, m, coords, _ in arcs_raw:
        all_ll.append(coords)
    for p in points:
        all_ll.append(np.array([[p.lon, p.lat]]))
    if not all_ll:
        raise ValueError("Nothing to draw: give a country, points or lines")
    pts = np.concatenate(all_ll)
    if model is None:
        if spec.center:
            lon0, lat0 = spec.center
        else:
            # centre of the points on the sphere
            v = np.c_[np.cos(np.radians(pts[:, 1])) * np.cos(np.radians(pts[:, 0])),
                      np.cos(np.radians(pts[:, 1])) * np.sin(np.radians(pts[:, 0])),
                      np.sin(np.radians(pts[:, 1]))].mean(0)
            lon0 = math.degrees(math.atan2(v[1], v[0]))
            lat0 = math.degrees(math.atan2(v[2], math.hypot(v[0], v[1])))
    elif spec.center:
        lon0, lat0 = spec.center
    radius_km = float(geo.angular_distance(lon0, lat0, pts[:, 0], pts[:, 1]).max()) * 111.2
    if model is not None and not spec.center:    # AEQD distance from the centre is exact
        radius_km = max(radius_km, float(np.hypot(hull_xy[:, 0], hull_xy[:, 1]).max()) / 1000)
    display = geo.choose_display(spec.projection, lon0, lat0, radius_km, lats=pts[:, 1])
    if display.kind == "aeqd" and model is not None and not spec.center:
        display = geo.Display("aeqd", model.lon0, model.lat0, view_deg=radius_km / 111.2)
        display.crs = model.crs

    # view box in display coords
    xs, ys = [], []
    direct = model is not None and display.kind == "aeqd" and display.crs == model.crs
    if direct:                                   # frame the country in metres, not via lon/lat
        xs += list(hull_xy[:, 0]); ys += list(hull_xy[:, 1])
    for c in (all_ll[n_hull:] if direct else all_ll):
        segs = display.project_lines(c) if len(c) > 1 else [display.fwd_xy(c)]
        for s in segs:
            s = s[np.isfinite(s).all(1)]
            xs += list(s[:, 0]); ys += list(s[:, 1])
    if display.kind == "orthographic":
        r = geo.R_EARTH
        x0, y0, x1, y1 = -r, -r, r, r
    else:
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    w, h = max(x1 - x0, 1e4), max(y1 - y0, 1e4)
    margin = float(opts.get("margin", 0.08)) if display.kind != "orthographic" else 0.03
    x0 -= w * margin; x1 += w * margin; y0 -= h * margin; y1 += h * margin
    if display.kind == "robinson":
        # don't extend beyond the world outline
        wx, wy = display.fwd(np.array([display.lon0 - 179.99, display.lon0 + 179.99, display.lon0]),
                             np.array([0, 0, 89.99]))
        x0, x1 = max(x0, wx[0]), min(x1, wx[1]); y0, y1 = max(y0, -wy[2]), min(y1, wy[2])
    size = size_in or opts.get("size_in", [10, 10])
    aspect = (size[1] - 0.95) / size[0]           # header strip for title
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w, h = x1 - x0, y1 - y0
    if h / w < aspect:
        h = w * aspect
    else:
        w = h / aspect
    view = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)

    scale = spec.scale
    if scale == "auto":
        scale = geo.scale_for_extent(w / 1000)
        if for_web and scale == "10m" and w > 800_000:
            scale = "50m"

    sc = Scene(spec=spec, display=display, view=view, scale=scale, model=model, lon0=lon0, warnings=warns)
    sc.center_xy = tuple(np.ravel(display.fwd(lon0, lat0)))

    # --- country, rings ------------------------------------------------------
    if model is not None:
        # re-load the country at the map scale for a crisper or lighter outline
        if scale != model.country.scale and model.country.pov == "default":
            try:
                c2 = data.find_country(model.country.code, scale, pov="default")
                model.country = c2
            except Exception:
                pass
        sc.country_xy = _model_to_display(model, display, model.poly_m, lon0)
        if model.border != "full":
            sc.border_xy = _model_to_display(model, display, model.border_m, lon0)
        from .styles import get_theme, ring_colors
        rings = model.rings(cspec.get("rings_out_km", []), cspec.get("rings_in_km", []))
        outs = [r for r in rings if r.direction == "out"]
        ins = [r for r in rings if r.direction == "in"]
        theme = get_theme(spec.theme)
        cols_out = ring_colors(theme, len(outs))
        cols_in = ring_colors(theme, len(ins))[::-1] if ins else []
        for r, col in zip(outs + ins, cols_out + cols_in):
            sr = SceneRing(r.km, r.direction, _model_to_display(model, display, r.band, lon0),
                           _model_to_display(model, display, r.outline, lon0),
                           pct_remaining=r.pct_remaining, color=col)
            sr._band_m, sr._outline_m = r.band, r.outline
            sc.rings.append(sr)
        for p in points:
            p.border = model.distance_to_border(p.lon, p.lat)

    for p in points:
        p.xy = tuple(np.ravel(display.fwd(p.lon, p.lat)))
    sc.points = points
    for a, b, m, coords, lab in arcs_raw:
        sc.arcs.append(Arc(a, b, m, coords, display.project_lines(coords), lab))

    # --- basemap layers -------------------------------------------------------
    sc.layers = load_basemap(sc, for_web=for_web)

    # cities
    minpop = opts.get("show_cities_min_pop")
    if minpop is None:
        minpop = 5_000_000 if w > 6e6 else 1_000_000 if w > 2e6 else 250_000 if w > 6e5 else 50_000
    if minpop and minpop > 0:
        vb = box(*view)
        named_pts = {(round(p.lon, 2), round(p.lat, 2)) for p in points}
        cand = sorted(data.cities_with_min_pop(int(minpop)), key=lambda c: -c.pop)
        lons = np.array([c.lon for c in cand]); lats = np.array([c.lat for c in cand])
        if len(cand):
            ok = geo.angular_distance(display.lon0, display.lat0, lons, lats) < (88 if display.kind == "orthographic" else 175)
            cx_, cy_ = display.fwd(lons, lats)
            for c, x, y, k in zip(cand, cx_, cy_, ok):
                if k and np.isfinite(x) and vb.contains(Point(x, y)) and (round(c.lon, 2), round(c.lat, 2)) not in named_pts:
                    if any(c.name.lower() == p.name.lower() for p in points):
                        continue
                    sc.cities.append((c, (x, y)))
    for wmsg in warns:
        warnings.warn(wmsg, stacklevel=2)
    return sc


def view_clip_ll(sc: Scene, grow: float = 0.15):
    """The view (plus a margin) as a lon/lat polygon, for culling layers."""
    x0, y0, x1, y1 = sc.view
    w, h = x1 - x0, y1 - y0
    vb = box(x0 - grow * w, y0 - grow * h, x1 + grow * w, y1 + grow * h)
    return vb


def load_basemap(sc: Scene, for_web: bool = False) -> dict:
    """Natural Earth layers projected and clipped to the view (+margin)."""
    opts = sc.spec.options
    x0, y0, x1, y1 = sc.view
    w, h = x1 - x0, y1 - y0
    g = 0.6 if for_web else 0.1          # web maps can be panned/zoomed out, so keep more context
    clip = box(x0 - g * w, y0 - g * h, x1 + g * w, y1 + g * h)
    tol = w / (1600 if not for_web else 900)          # simplification tolerance (display metres)
    pov = sc.model.country.pov if sc.model is not None else "default"
    code = sc.model.country.code if sc.model is not None else None
    disp = sc.display

    def proj(geom, polygon=True):
        try:
            g = disp.project(geom)
        except Exception:
            return None
        if g is None or g.is_empty:
            return None
        try:
            if not g.is_valid:
                g = shapely.make_valid(g)
            if not g.intersects(clip):
                return None
            g = g.intersection(clip)
        except shapely.errors.GEOSException:
            try:                         # last resort: a zero-width buffer rebuilds the polygon
                g = (g.buffer(0) if polygon else g).intersection(clip)
            except shapely.errors.GEOSException:
                return None
        g = geo.polygonal(g) if polygon else geo.lineal(g)
        if g.is_empty:
            return None
        g = shapely.simplify(g, tol, preserve_topology=True)
        return g if not g.is_empty else None

    layers: dict[str, list] = {}
    # countries (neighbours + the subject country for context)
    cscale = sc.scale if pov == "default" else "10m"
    out = []
    for p, g in data.load_countries(cscale, pov):
        if p["ADM0_A3"] == code:
            continue
        pg = proj(g)
        if pg is not None:
            out.append((p, pg))
    layers["countries"] = out
    land_scale = sc.scale if sc.scale != "10m" else "50m"
    if sc.display.kind == "orthographic" or sc.display.is_global:
        layers["land"] = [(p, g) for p, g in ((p, proj(g)) for p, g in data.load_layer(land_scale, "land")) if g is not None]
    if opts.get("lakes", True):
        layers["lakes"] = [(p, g) for p, g in ((p, proj(g)) for p, g in data.load_layer(land_scale, "lakes")) if g is not None]
    if opts.get("rivers", False):
        layers["rivers"] = [(p, g) for p, g in ((p, proj(g, False)) for p, g in data.load_layer(land_scale, "rivers_lake_centerlines")) if g is not None]
    if opts.get("show_states", False):
        st = []
        for p, g in data.load_layer("50m", "admin_1_states_provinces"):
            if code and p.get("adm0_a3") != code:
                continue
            pg = proj(g)
            if pg is not None:
                st.append((p, pg))
        layers["states"] = st
    if opts.get("graticule", True):
        layers["graticule"] = graticule(sc, clip)
    return layers


def graticule(sc: Scene, clip) -> list:
    w_km = (sc.view[2] - sc.view[0]) / 1000
    step = next(s for s, lim in [(1, 600), (2, 1500), (5, 4000), (10, 10000), (15, 20000), (30, 1e12)] if w_km < lim)
    lines = []
    lat_lim = 80 if sc.display.kind == "mercator" else 90
    for lon in np.arange(-180, 180, step):
        lats = np.linspace(-lat_lim, lat_lim, 361)
        lines.append(({"lon": float(lon)}, np.c_[np.full_like(lats, lon), lats]))
    for lat in np.arange(-90 + step, 90, step):
        if abs(lat) > lat_lim:
            continue
        lons = np.linspace(-180, 180, 721)
        lines.append(({"lat": float(lat)}, np.c_[lons, np.full_like(lons, lat)]))
    out = []
    for props, c in lines:
        if sc.display.kind in ("aeqd",):
            d = geo.angular_distance(sc.display.lon0, sc.display.lat0, c[:, 0], c[:, 1])
            ok = d < min(170, sc.display.view_deg + 40)
            segs, start = [], None
            for i, k in enumerate(list(ok) + [False]):
                if k and start is None:
                    start = i
                elif not k and start is not None:
                    if i - start > 1:
                        segs.append(c[start:i])
                    start = None
        else:
            segs = [c]
        parts = []
        for s in segs:
            for xy in sc.display.project_lines(s):
                xy = xy[np.isfinite(xy).all(1)]
                if len(xy) > 1:
                    parts.append(LineString(xy))
        if not parts:
            continue
        g = geo.lineal(MultiLineString(parts).intersection(clip))
        if not g.is_empty:
            out.append((props, g))
    return out
