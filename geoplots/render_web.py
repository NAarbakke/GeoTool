"""Self-contained interactive HTML (Leaflet + Turf inlined, no tiles, no network)."""
from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import mapping

from . import geo
from .data import VENDOR
from .scene import Scene, build_scene
from .spec import Spec
from .styles import css_rgba, get_theme, hexa, is_dark

# Patterns that would make a browser fetch something from the network.
FETCH_PATTERNS = [
    r"""\bsrc\s*=\s*["']?https?://""", r"""\bhref\s*=\s*["']?https?://[^"']*\.(css|js|woff2?|png|jpg)""",
    r"""url\(\s*["']?https?://""", r"""@import\s+["']?(url\()?\s*["']?https?://""",
    r"""fetch\(\s*["']https?://""", r"""\.open\(\s*["']GET["']\s*,\s*["']https?://""",
    r"""\{s\}\.tile""", r"""tile\.openstreetmap""",
]


def network_fetches(html: str) -> list[str]:
    """Return any network-fetching references in an HTML string (should be empty)."""
    hits = []
    for pat in FETCH_PATTERNS:
        hits += [m.group(0) for m in re.finditer(pat, html, flags=re.I)]
    return hits


# ---------------------------------------------------------------- geometry → GeoJSON (lon/lat)
def _round(obj, nd=4):
    if isinstance(obj, (list, tuple)):
        if obj and isinstance(obj[0], (int, float)):
            return [round(float(v), nd) for v in obj]
        return [_round(o, nd) for o in obj]
    return obj


def to_ll(sc: Scene, geom_xy):
    """Display-metre geometry → lon/lat, unwrapped and windowed around the scene centre."""
    if geom_xy is None or geom_xy.is_empty:
        return None
    w = sc.view[2] - sc.view[0]
    g = shapely.segmentize(geom_xy, w / 150)

    def inv(x, y):
        lo, la = sc.display.inv(x, y)
        return lo, la
    g = shapely.transform(g, lambda x, y: inv(x, y), interleaved=False)
    g = _drop_nonfinite(g)
    if g is None or g.is_empty:
        return None
    g = geo.unwrap_geom(g)
    try:
        g = geo.window(g, sc.lon0) if not g.geom_type == "Point" else g
    except Exception:
        g = shapely.make_valid(g)
        g = geo.window(g, sc.lon0)
    if g is None or g.is_empty:
        return None
    return g


def _drop_nonfinite(g):
    """Remove vertices that fell outside the projection (inverse gave inf/NaN)."""
    from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon
    if g is None or g.is_empty:
        return g
    c = shapely.get_coordinates(g)
    if np.isfinite(c).all():
        return g
    if "Polygon" in g.geom_type:
        keep = [p for p in geo.iter_polys(g) if np.isfinite(np.asarray(p.exterior.coords)).all()]
        keep = [Polygon(p.exterior, [r for r in p.interiors if np.isfinite(np.asarray(r.coords)).all()]) for p in keep]
        return MultiPolygon(keep) if keep else None
    parts = []
    for ln in geo.iter_lines_only(g):
        xy = np.asarray(ln.coords)
        ok = np.isfinite(xy).all(1)
        run = []
        for k, p in zip(ok, xy):
            if k:
                run.append(p)
            else:
                if len(run) > 1:
                    parts.append(LineString(run))
                run = []
        if len(run) > 1:
            parts.append(LineString(run))
    return MultiLineString(parts) if parts else None


def feature(geom_ll, props=None, nd=4):
    if geom_ll is None or geom_ll.is_empty:
        return None
    m = mapping(geom_ll)
    return {"type": "Feature", "properties": props or {}, "geometry": {"type": m["type"],
            "coordinates": _round(m["coordinates"], nd)}}


def fc(features):
    return {"type": "FeatureCollection", "features": [f for f in features if f]}


def near_lon(coords, lon0):
    c = np.asarray(coords, float).copy()
    k = np.round((np.mean(c[:, 0]) - lon0) / 360)
    c[:, 0] -= 360 * k
    return c


# ---------------------------------------------------------------- terrain overlay
def hillshade_overlay(sc: Scene, theme, px=900):
    """Shaded relief on a Web-Mercator-regular grid (so it lines up in Leaflet) as a PNG data URI."""
    from PIL import Image
    from . import terrain
    o = sc.spec.terrain or {}
    dem = terrain.load_dem(o.get("source") or None)
    x0, y0, x1, y1 = sc.view
    gw, gh = 0.35 * (x1 - x0), 0.35 * (y1 - y0)
    x0, y0, x1, y1 = x0 - gw, y0 - gh, x1 + gw, y1 + gh
    xs = np.linspace(x0, x1, 60); ys = np.linspace(y0, y1, 60)
    X, Y = np.meshgrid(xs, ys)
    lo, la = sc.display.inv(X, Y)
    ok = np.isfinite(lo)
    if not ok.any():
        return None
    lo = geo.unwrap_lons(lo[ok]); la = la[ok]
    lo = lo - 360 * np.round((np.mean(lo) - sc.lon0) / 360)
    west, east = float(lo.min()), float(lo.max())
    south, north = float(max(la.min(), -84)), float(min(la.max(), 84))
    merc = lambda lat: np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))
    nx = px
    ny = int(px * (merc(north) - merc(south)) / np.radians(east - west))
    ny = max(50, min(ny, 1600))
    lons = np.linspace(west, east, nx)
    my = np.linspace(merc(south), merc(north), ny)
    lats = np.degrees(2 * np.arctan(np.exp(my)) - np.pi / 2)
    LO, LA = np.meshgrid(lons, lats)
    z = dem.sample(LO, LA)
    res = max(dem.res_m, (east - west) * 111_000 * np.cos(np.radians((north + south) / 2)) / nx)
    rgb = terrain.shade(z, theme, res, azimuth=o.get("azimuth", 315), altitude=o.get("altitude", 40),
                        vert_exag=o.get("vert_exag"), blend=o.get("blend", "soft"))
    img = (np.clip(rgb[::-1], 0, 1) * 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(img, "RGBA").save(buf, format="PNG", optimize=True)
    return {"url": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
            "bounds": [[south, west], [north, east]]}


# ---------------------------------------------------------------- scene → JSON payload
def scene_payload(sc: Scene, theme) -> dict:
    L = sc.layers
    feats = {}
    feats["countries"] = fc(feature(to_ll(sc, g), {"name": p.get("NAME", "")}) for p, g in L.get("countries", []))
    feats["lakes"] = fc(feature(to_ll(sc, g)) for _, g in L.get("lakes", []))
    feats["land"] = fc(feature(to_ll(sc, g)) for _, g in L.get("land", []))
    feats["graticule"] = fc(feature(to_ll(sc, g), {}, 3) for _, g in L.get("graticule", []))
    feats["states"] = fc(feature(to_ll(sc, g)) for _, g in L.get("states", []))
    rings = []
    for r in sorted(sc.rings, key=lambda r: (r.direction != "out", -r.km)):
        tip = (f"{r.km:,.0f} km from border" if r.direction == "out"
               else f"{r.km:,.0f} km inside the border · {r.pct_remaining:.0f}% of the country is farther in")
        rings.append({"km": r.km, "dir": r.direction, "color": hexa(r.color), "tip": tip,
                      "band": feature(to_ll(sc, r.band)), "outline": feature(to_ll(sc, r.outline), {}, 4)})
    country = None
    border_lines = None
    if sc.model is not None:
        cll = to_ll(sc, sc.country_xy)
        country = {"name": sc.model.country.name, "code": sc.model.country.code, "border": sc.model.border,
                   "geom": feature(cll, {"name": sc.model.country.name})}
        bxy = sc.border_xy if sc.border_xy is not None and not sc.border_xy.is_empty else sc.country_xy.boundary
        bll = to_ll(sc, shapely.simplify(bxy, (sc.view[2] - sc.view[0]) / 3000))
        border_lines = feature(bll, {})
        if sc.border_xy is not None:
            country["highlight"] = feature(to_ll(sc, sc.border_xy))
    arcs = []
    for a in sc.arcs:
        c = near_lon(a.coords_ll, sc.lon0)
        arcs.append({"from": a.a.name, "to": a.b.name, "km": round(a.m.km, 1), "mi": round(a.m.mi, 1),
                     "az": round(a.m.azimuth, 1), "label": a.label,
                     "coords": [[round(y, 4), round(x, 4)] for x, y in c]})
    pts = []
    for p in sc.points:
        lon = p.lon - 360 * round((p.lon - sc.lon0) / 360)
        d = None
        if p.border is not None:
            b = p.border
            d = {"km": round(b.km, 1), "inside": bool(b.inside), "nlat": round(b.nearest_lat, 4),
                 "nlon": round(b.nearest_lon - 360 * round((b.nearest_lon - sc.lon0) / 360), 4), "az": round(b.azimuth)}
        pts.append({"name": p.name, "lat": round(p.lat, 5), "lon": round(lon, 5), "border": d, "label": p.label})
    cities = [{"name": c.name, "lat": round(c.lat, 4), "lon": round(c.lon - 360 * round((c.lon - sc.lon0) / 360), 4),
               "pop": c.pop} for c, _ in sc.cities[:150]]
    # view bounds
    x0, y0, x1, y1 = sc.view
    bx = np.r_[np.linspace(x0, x1, 20), np.full(20, x1), np.linspace(x1, x0, 20), np.full(20, x0)]
    by = np.r_[np.full(20, y0), np.linspace(y0, y1, 20), np.full(20, y1), np.linspace(y1, y0, 20)]
    lo, la = sc.display.inv(bx, by)
    ok = np.isfinite(lo)
    lo = geo.unwrap_lons(lo[ok]); la = la[ok]
    lo = lo - 360 * np.round((np.mean(lo) - sc.lon0) / 360)
    if sc.display.kind in ("orthographic", "robinson") or sc.width_km > 15000:
        allc = [(a[1], a[0]) for ar in arcs for a in ar["coords"]] + [(p["lon"], p["lat"]) for p in pts]
        if allc:
            arr = np.array(allc)
            lo, la = arr[:, 0], arr[:, 1]
            pad_lo = max(10, np.ptp(lo) * 0.1); pad_la = max(8, np.ptp(la) * 0.1)
            lo = np.r_[lo.min() - pad_lo, lo.max() + pad_lo]; la = np.r_[la.min() - pad_la, la.max() + pad_la]
    bounds = [[float(max(la.min(), -84)), float(lo.min())], [float(min(la.max(), 84)), float(lo.max())]]
    out = {"title": sc.spec.title, "subtitle": sc.spec.subtitle, "layers": feats, "rings": rings,
           "country": country, "borderLines": border_lines, "arcs": arcs, "points": pts, "cities": cities,
           "bounds": bounds, "credits": " · ".join(sc.credits)}
    if sc.spec.has_terrain:
        try:
            out["hillshade"] = hillshade_overlay(sc, theme)
            out["credits"] = " · ".join([*sc.credits, "Elevation: NOAA ETOPO"]) if "ETOPO" not in out["credits"] else out["credits"]
        except Exception as e:  # terrain is decoration in HTML; never fail the page for it
            out["hillshade"] = None
            out["hillshadeError"] = str(e)
    return out


# ---------------------------------------------------------------- assets
def _b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode()


def _leaflet_css() -> str:
    css = (VENDOR / "js/leaflet/leaflet.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)      # comments only hold bug-tracker links
    imgs = VENDOR / "js/leaflet/images"

    def repl(m):
        name = m.group(1)
        p = imgs / name
        if p.exists():
            return f"url(data:image/png;base64,{_b64(p)})"
        return "none"
    return re.sub(r"url\(images/([^)]+)\)", repl, css)


def _js(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("</script", "<\\/script")


def _fonts_css() -> str:
    out = []
    for name, weight in (("Inter-Regular.woff2", 400), ("Inter-SemiBold.woff2", 600)):
        p = VENDOR / "fonts" / name
        if p.exists():
            out.append(f"@font-face{{font-family:'Inter';font-weight:{weight};font-style:normal;"
                       f"src:url(data:font/woff2;base64,{_b64(p)}) format('woff2');}}")
    return "\n".join(out)


def theme_payload(t: dict) -> dict:
    keys = ["bg", "ocean", "land", "neighbour", "neighbour_edge", "country", "country_edge", "border_highlight",
            "lakes", "graticule", "line", "point", "point_edge", "city", "city_label", "label", "label_halo", "title",
            "subtitle", "credit", "legend_bg", "legend_text", "states_edge"]
    out = {}
    for k in keys:
        v = t.get(k)
        out[k] = css_rgba(v) if v else None
    out["glow"] = bool(t.get("glow"))
    out["dark"] = is_dark(t)
    out["band_alpha"] = t["band_alpha"] if (t.get("name") != "x") else 0.1
    out["ring_dash"] = "6 4" if t["ring_ls"] != "-" else None
    out["ring_lw"] = t["ring_lw"] * 1.3
    out["country_lw"] = t["country_lw"] * 1.3
    out["line_lw"] = t["line_lw"] * 1.4
    return out


# ---------------------------------------------------------------- page
PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>__LEAFLET_CSS__</style>
<style>__FONTS__
:root{--bg:__BG__;--ocean:__OCEAN__;--fg:__FG__;--muted:__MUTED__;--panel:__PANEL__;--edge:__EDGE__;--accent:__ACCENT__}
html,body{margin:0;height:100%;background:var(--bg);color:var(--fg);font-family:Inter,system-ui,sans-serif}
header{padding:14px 20px 8px}
h1{margin:0;font-size:22px;font-weight:600;letter-spacing:-.01em}
.sub{color:var(--muted);font-size:13px;margin-top:3px}
.maps{display:flex;gap:10px;padding:0 10px 10px;height:calc(100% - 78px);box-sizing:border-box}
.mapwrap{flex:1;position:relative;display:flex;flex-direction:column;min-width:0}
.ptitle{font-size:13px;font-weight:600;padding:2px 4px 6px}
.map{flex:1;background:var(--ocean);border-radius:6px}
.leaflet-container{font-family:Inter,system-ui,sans-serif;background:var(--ocean)}
.legend,.tools{background:var(--panel);color:var(--fg);border:1px solid var(--edge);border-radius:6px;padding:8px 10px;font-size:12px;line-height:1.5;max-width:270px}
.legend .sw{display:inline-block;width:18px;height:0;border-top:2px dashed;vertical-align:middle;margin-right:6px}
.legend .sw.solid{border-top-style:solid}
.legend b{font-weight:600}
.tools button{font:inherit;font-size:12px;background:transparent;color:var(--fg);border:1px solid var(--edge);border-radius:4px;padding:3px 8px;margin:2px 4px 2px 0;cursor:pointer}
.tools button.on{background:var(--accent);color:var(--bg);border-color:var(--accent)}
.tools .hint{color:var(--muted);font-size:11px;margin-top:4px}
.lbl{background:transparent;border:0;box-shadow:none;color:var(--fg);font-weight:600;font-size:12px;text-shadow:0 0 3px var(--bg),0 0 3px var(--bg),0 0 2px var(--bg)}
.lbl:before{display:none}
.city{font-weight:400;font-size:11px;opacity:.85}
.leaflet-tooltip{font-family:Inter,system-ui,sans-serif}
.leaflet-popup-content{font-size:12.5px;line-height:1.5}
.leaflet-control-attribution{background:var(--panel)!important;color:var(--muted)!important;font-size:10px}
</style>
</head><body>
<header><h1>__TITLE__</h1><div class="sub">__SUBTITLE__</div></header>
<div class="maps" id="maps"></div>
<script>__LEAFLET_JS__</script>
<script>__TURF_JS__</script>
<script>
const THEME = __THEME__;
const PANELS = __PANELS__;
const fmt = (x, d=0) => x.toLocaleString('en-US', {maximumFractionDigits: d, minimumFractionDigits: d});
function glowLine(group, latlngs, color, w, dash){
  latlngs = (latlngs || []).filter(ll => ll && isFinite(ll[0]) && isFinite(ll[1]));
  if (latlngs.length < 2) return null;
  if (THEME.glow){
    L.polyline(latlngs, {color, weight: w*5, opacity: .08, interactive:false}).addTo(group);
    L.polyline(latlngs, {color, weight: w*2.5, opacity: .2, interactive:false}).addTo(group);
  }
  return L.polyline(latlngs, {color, weight: w, opacity: 1, dashArray: dash||null}).addTo(group);
}
function lineStrings(geom){
  if (!geom) return [];
  const g = geom.geometry || geom;
  if (g.type === 'LineString') return [g.coordinates];
  if (g.type === 'MultiLineString') return g.coordinates;
  if (g.type === 'Polygon') return g.coordinates;
  if (g.type === 'MultiPolygon') return g.coordinates.flat();
  if (g.type === 'GeometryCollection') return g.geometries.flatMap(lineStrings);
  return [];
}
function buildMap(el, P){
  const map = L.map(el, {zoomSnap: .25, worldCopyJump: false, preferCanvas: false, attributionControl: true});
  map.fitBounds(P.bounds, {padding:[10,10], animate:false});   // view first: renderers need bounds
  map.attributionControl.setPrefix('Leaflet');
  map.attributionControl.addAttribution(P.credits);
  map.createPane('relief').style.zIndex = 250;
  if (P.hillshade) L.imageOverlay(P.hillshade.url, P.hillshade.bounds, {pane:'relief', interactive:false}).addTo(map);
  const relief = !!P.hillshade;
  const lay = P.layers;
  if (THEME.land && lay.land.features.length) L.geoJSON(lay.land, {interactive:false, style:{stroke:false, fillColor:THEME.land, fillOpacity:relief?0:1}}).addTo(map);
  L.geoJSON(lay.graticule, {interactive:false, style:{color:THEME.graticule, weight:.6}}).addTo(map);
  L.geoJSON(lay.countries, {style:{color:relief?'rgba(255,255,255,.45)':THEME.neighbour_edge, weight:.7, fillColor:THEME.neighbour, fillOpacity:relief?0:1},
    onEachFeature:(f,l)=>l.bindTooltip(f.properties.name, {sticky:true})}).addTo(map);
  // ring bands (outer first), then the country, then ring outlines
  const bands = L.layerGroup().addTo(map), outlines = L.layerGroup();
  P.rings.forEach(r => {
    if (r.band && !relief) L.geoJSON(r.band, {style:{stroke:false, fillColor:r.color, fillOpacity:THEME.band_alpha*1.6}}).bindTooltip(r.tip, {sticky:true}).addTo(bands);
  });
  if (P.country && P.country.geom){
    L.geoJSON(P.country.geom, {style:{stroke:false, fillColor:THEME.country, fillOpacity:relief?0:1}})
      .bindTooltip(P.country.name, {sticky:true}).addTo(map);
  }
  if (!relief && THEME.lakes) L.geoJSON(lay.lakes, {interactive:false, style:{stroke:false, fillColor:THEME.lakes, fillOpacity:1}}).addTo(map);
  if (lay.states.features.length) L.geoJSON(lay.states, {interactive:false, style:{color:THEME.states_edge, weight:.5, fill:false}}).addTo(map);
  // in-rings bands above the country fill
  P.rings.filter(r=>r.dir==='in').forEach(r => {
    if (r.band && !relief) L.geoJSON(r.band, {style:{stroke:false, fillColor:r.color, fillOpacity:THEME.band_alpha*1.6}}).bindTooltip(r.tip, {sticky:true}).addTo(map);
  });
  outlines.addTo(map);
  P.rings.forEach(r => {
    const col = relief ? 'rgba(255,255,255,.95)' : r.color;
    lineStrings(r.outline).forEach(cs => {
      const pl = glowLine(outlines, cs.map(c=>[c[1],c[0]]), col, THEME.ring_lw, r.dir==='in' ? '2 4' : THEME.ring_dash);
      if (pl) pl.bindTooltip(r.tip, {sticky:true});
    });
  });
  const borderGroup = L.layerGroup().addTo(map);
  if (P.country && P.country.geom){
    lineStrings(P.country.geom).forEach(cs => glowLine(borderGroup, cs.map(c=>[c[1],c[0]]), relief ? '#ffd166' : THEME.country_edge, THEME.country_lw));
    if (P.country.highlight) lineStrings(P.country.highlight).forEach(cs => glowLine(borderGroup, cs.map(c=>[c[1],c[0]]), THEME.border_highlight, THEME.country_lw*1.8));
  }
  // arcs
  P.arcs.forEach(a => {
    const pl = glowLine(map, a.coords, THEME.line, THEME.line_lw);
    if (!pl) return;
    pl.bindPopup(`<b>${a.from} → ${a.to}</b><br>${fmt(a.km)} km · ${fmt(a.mi)} mi<br>Initial bearing ${fmt(a.az)}°`);
    pl.bindTooltip(a.label || `${fmt(a.km)} km`, {sticky:true});
    const mid = a.coords[Math.floor(a.coords.length/2)];
    if (a.label) L.tooltip({permanent:true, direction:'right', className:'lbl', offset:[8,0]}).setLatLng(mid).setContent(a.label).addTo(map);
  });
  // cities and points
  P.cities.forEach(c => {
    L.circleMarker([c.lat, c.lon], {radius:2.5, color:THEME.city, weight:0, fillColor:THEME.city, fillOpacity:.9})
      .bindTooltip(`${c.name}<br><span style="opacity:.7">pop. ${fmt(c.pop)}</span>`).addTo(map);
  });
  P.points.forEach(p => {
    const m = L.circleMarker([p.lat, p.lon], {radius:5.5, color:THEME.point_edge, weight:1.2, fillColor:THEME.point, fillOpacity:1}).addTo(map);
    let html = `<b>${p.name}</b><br>${fmt(p.lat,4)}, ${fmt(p.lon,4)}`;
    if (p.border) html += `<br>${p.border.inside ? 'Inside' : 'Outside'} ${P.country.name}: <b>${fmt(p.border.km,1)} km</b> to the border (bearing ${p.border.az}°)`;
    m.bindPopup(html);
    if (p.label) m.bindTooltip(p.name, {permanent:true, direction:'right', className:'lbl', offset:[6,0]});
  });
  // legend
  const legend = L.control({position:'topright'});
  legend.onAdd = () => {
    const d = L.DomUtil.create('div', 'legend');
    let h = '';
    if (P.country) h += `<b>${P.country.name}</b> · border: ${P.country.border}<br>`;
    P.rings.slice().sort((a,b)=> (a.dir===b.dir ? a.km-b.km : (a.dir==='out'?-1:1))).forEach(r => {
      h += `<span class="sw" style="border-color:${r.color}"></span>${r.tip}<br>`;
    });
    P.arcs.forEach(a => { h += `<span class="sw solid" style="border-color:${THEME.line}"></span>${a.from} → ${a.to}: ${fmt(a.km)} km<br>`; });
    d.innerHTML = h || 'GeoPlots';
    L.DomEvent.disableClickPropagation(d);
    return d;
  };
  legend.addTo(map);
  // tools: measure + border distance
  const tools = L.control({position:'bottomleft'});
  const measure = L.layerGroup().addTo(map);
  let mode = 'border', first = null;
  const borderLines = lineStrings(P.borderLines).filter(c => c.length > 1 && c.every(p => isFinite(p[0]) && isFinite(p[1]))).map(c => turf.lineString(c));
  const countryPoly = P.country && P.country.geom ? P.country.geom : null;
  tools.onAdd = () => {
    const d = L.DomUtil.create('div', 'tools');
    d.innerHTML = `<button data-m="measure">Measure</button>` + (borderLines.length ? `<button data-m="border" class="on">Border distance</button>` : '') +
      `<button data-m="clear">Clear</button><div class="hint"></div>`;
    const hint = d.querySelector('.hint');
    const setHint = () => hint.textContent = mode === 'measure' ? 'Click two points to measure the geodesic distance.' :
      (borderLines.length ? 'Click anywhere for the distance to the border.' : 'Click two points with Measure.');
    if (!borderLines.length) mode = 'measure';
    d.querySelectorAll('button').forEach(b => b.onclick = (e) => {
      const m = b.dataset.m;
      if (m === 'clear'){ measure.clearLayers(); first = null; return; }
      mode = m; first = null;
      d.querySelectorAll('button[data-m=measure],button[data-m=border]').forEach(x => x.classList.toggle('on', x.dataset.m === mode));
      setHint();
    });
    setHint();
    d.querySelector(`button[data-m=${mode}]`).classList.add('on');
    L.DomEvent.disableClickPropagation(d);
    return d;
  };
  tools.addTo(map);
  map.on('click', e => {
    const pt = turf.point([e.latlng.lng, e.latlng.lat]);
    if (mode === 'measure'){
      if (!first){ first = pt; L.circleMarker(e.latlng, {radius:4, color:THEME.line, fillOpacity:1}).addTo(measure); return; }
      const km = turf.distance(first, pt, {units:'kilometers'});
      const brg = (turf.bearing(first, pt) + 360) % 360;
      const gc = turf.greatCircle(first, pt, {npoints: 100});
      lineStrings(gc).forEach(cs => glowLine(measure, cs.map(c=>[c[1],c[0]]), THEME.line, THEME.line_lw, '4 3'));
      L.circleMarker(e.latlng, {radius:4, color:THEME.line, fillOpacity:1}).addTo(measure)
        .bindPopup(`<b>${fmt(km)} km</b> · ${fmt(km/1.609344)} mi<br>Initial bearing ${fmt(brg)}°`).openPopup();
      first = null;
      return;
    }
    if (!borderLines.length) return;
    let best = null;
    borderLines.forEach(ls => {
      const np = turf.nearestPointOnLine(ls, pt, {units:'kilometers'});
      if (!best || np.properties.dist < best.properties.dist) best = np;
    });
    const km = Math.min(...borderLines.map(ls => turf.pointToLineDistance(pt, ls, {units:'kilometers', method:'geodesic'})));
    let inside = null;
    if (countryPoly){ try { inside = turf.booleanPointInPolygon(pt, countryPoly); } catch(err) {} }
    measure.clearLayers();
    const nl = [best.geometry.coordinates[1], best.geometry.coordinates[0]];
    L.polyline([e.latlng, nl], {color: THEME.line, weight: 1.5, dashArray: '3 3'}).addTo(measure);
    L.circleMarker(nl, {radius:3.5, color:THEME.line, fillOpacity:1}).addTo(measure);
    L.popup().setLatLng(e.latlng).setContent(
      `${inside === null ? '' : (inside ? 'Inside ' : 'Outside ') + P.country.name + '<br>'}<b>${fmt(km,1)} km</b> to the nearest border point`
    ).openOn(map);
  });
  return map;
}
const host = document.getElementById('maps');
const els = PANELS.map(P => {
  const wrap = document.createElement('div'); wrap.className = 'mapwrap';
  if (PANELS.length > 1){ const t = document.createElement('div'); t.className = 'ptitle'; t.textContent = P.title; wrap.appendChild(t); }
  const el = document.createElement('div'); el.className = 'map'; wrap.appendChild(el); host.appendChild(wrap);
  return el;
});
PANELS.forEach((P, i) => buildMap(els[i], P));
</script>
</body></html>
"""


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_html(spec: Spec, output) -> Path:
    from .styles import register_fonts
    register_fonts()
    theme = get_theme(spec.theme)
    panels = spec.panel_specs()
    scenes = [build_scene(p, size_in=spec.options.get("size_in", [10, 10]), for_web=True) for p in panels]
    payload = [scene_payload(sc, theme) for sc in scenes]
    for p, ps in zip(payload, panels):
        p["title"] = ps.title
    t = theme_payload(theme)
    dark = is_dark(theme)
    html = PAGE
    subs = {
        "__TITLE__": _esc(spec.title or "GeoPlots"),
        "__SUBTITLE__": _esc(spec.subtitle),
        "__BG__": css_rgba(theme["bg"]), "__OCEAN__": css_rgba(theme["ocean"]),
        "__FG__": css_rgba(theme["title"]), "__MUTED__": css_rgba(theme["subtitle"]),
        "__PANEL__": css_rgba(theme["legend_bg"]), "__EDGE__": css_rgba(theme["neighbour_edge"]),
        "__ACCENT__": css_rgba(theme["line"]),
        "__THEME__": json.dumps(t),
        "__PANELS__": json.dumps(payload, separators=(",", ":")).replace("</", "<\\/"),
        "__FONTS__": _fonts_css(),
        "__LEAFLET_CSS__": _leaflet_css(),
        "__LEAFLET_JS__": _js(VENDOR / "js/leaflet/leaflet.js"),
        "__TURF_JS__": _js(VENDOR / "js/turf/turf.min.js"),
    }
    # substitute small placeholders first, large blobs last (so blobs are never re-scanned)
    for k in sorted(subs, key=lambda k: len(subs[k])):
        html = html.replace(k, subs[k])
    del dark
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    bad = network_fetches(html)
    if bad:
        raise RuntimeError(f"HTML would fetch from the network: {bad[:3]}")
    return out
