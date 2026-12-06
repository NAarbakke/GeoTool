"""Command line: python -m geoplots <command> ...

  render   configs/examples/india.toml [more.toml ...] [-o out/x.png]
  rings    --country Japan --rings 50,100,200 [--inner 10,20] [--theme paper] -o out/japan.png
  distance "Delhi" "London" [more places ...] [--theme neon] -o out/del-lon.html
  near     --lat 26.9 --lon 70.9 --country IND [--border land]
  list     countries|cities [--filter text]
  terrain  --country Nepal --style ridgeline [--theme paper] -o out/nepal.png
  animate  configs/examples/india.toml -o out/india.gif
"""
from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

from .data import LookupError_


def _floats(s: str | None) -> list[float]:
    return [float(x) for x in s.split(",") if x.strip()] if s else []


def _write(spec, outputs) -> list[Path]:
    from .render_static import render
    from .render_web import render_html
    written = []
    static = [o for o in outputs if Path(o).suffix.lower() in (".png", ".svg", ".pdf", ".jpg")]
    if static:
        written += render(spec, static)
    for o in outputs:
        if Path(o).suffix.lower() in (".html", ".htm"):
            written.append(render_html(spec, o))
        elif Path(o).suffix.lower() == ".gif":
            from .animate import animate_rings
            written.append(animate_rings(spec, o))
    return written


def _common(p):
    p.add_argument("--theme", default="midnight",
                   help="midnight | paper | neon | atlas | mono | forsvaret | forsvaret_natt")
    p.add_argument("-o", "--output", action="append", help="output file(s): .png .svg .pdf .html .gif")
    p.add_argument("--title")
    p.add_argument("--subtitle")
    p.add_argument("--projection", default="auto")
    p.add_argument("--scale", default="auto", help="110m | 50m | 10m | auto")
    p.add_argument("--dpi", type=int, default=200)
    p.add_argument("--size", default="10,10", help="figure size in inches, W,H")


def _opts(a) -> dict:
    from .spec import DEFAULT_OPTIONS
    o = dict(DEFAULT_OPTIONS)
    o["dpi"] = a.dpi
    o["size_in"] = _floats(a.size)
    return o


def cmd_render(a):
    from .spec import Spec
    for path in a.specs:
        spec = Spec.load(path)
        outs = a.output or spec.output or [f"out/{Path(path).stem}.png"]
        for w in _write(spec, outs):
            print("wrote", w)


def cmd_rings(a):
    from .spec import Spec
    country = {"name": a.country, "border": a.border, "parts": a.parts, "rings_out_km": _floats(a.rings),
               "rings_in_km": _floats(a.inner), "ring_style": a.ring_style, "accurate": a.accurate}
    rs = "/".join(f"{x:g}" for x in _floats(a.rings) or _floats(a.inner))
    spec = Spec.from_dict({"title": a.title or f"{a.country} · distance from border",
                           "subtitle": a.subtitle or (f"Rings at {rs} km" if rs else ""), "theme": a.theme,
                           "projection": a.projection, "scale": a.scale, "country": country,
                           "points": [{"name": n} for n in (a.point or [])], "options": _opts(a)})
    if a.pov:
        spec.options["pov"] = a.pov
    for w in _write(spec, a.output or [f"out/{a.country.lower().replace(' ', '_')}_rings.png"]):
        print("wrote", w)


def cmd_distance(a):
    from . import data, geo
    from .spec import Spec
    places = a.places
    if len(places) < 2:
        sys.exit("distance needs at least two places")
    pts = []
    for p in places:
        if "," in p and all(_isnum(x) for x in p.split(",")):
            lat, lon = (float(x) for x in p.split(","))
            pts.append({"name": f"{lat:.3f}, {lon:.3f}", "lat": lat, "lon": lon})
        else:
            c = data.find_city(p)
            pts.append({"name": p.split(",")[0], "lat": c.lat, "lon": c.lon})
    lines = [{"from": pts[i]["name"], "to": pts[i + 1]["name"]} for i in range(len(pts) - 1)]
    total = 0.0
    for l, i in zip(lines, range(len(pts) - 1)):
        m = geo.measure((pts[i]["lon"], pts[i]["lat"]), (pts[i + 1]["lon"], pts[i + 1]["lat"]))
        total += m.km
        print(f"{l['from']} → {l['to']}: {m.km:,.1f} km ({m.mi:,.1f} mi), initial bearing {m.azimuth:.1f}°")
    if len(lines) > 1:
        print(f"Total: {total:,.1f} km")
    if a.output:
        spec = Spec.from_dict({"title": a.title or " → ".join(p["name"] for p in pts),
                               "subtitle": a.subtitle or "Geodesic (great-circle) distance", "theme": a.theme,
                               "projection": a.projection, "scale": a.scale, "points": pts, "lines": lines,
                               "options": {**_opts(a), "show_cities_min_pop": None}})
        for w in _write(spec, a.output):
            print("wrote", w)


def _isnum(s):
    try:
        float(s); return True
    except ValueError:
        return False


def cmd_near(a):
    from . import data, geo
    pov = a.pov or None
    country = data.find_country(a.country, a.scale if a.scale != "auto" else "10m", pov=pov)
    land = None
    if a.border in ("land", "coast") and country.pov == "default":
        land = data.load_layer(country.scale, "admin_0_boundary_lines_land")
    model = geo.BorderModel.build(country, a.border, a.parts, accurate=a.accurate, land_lines=land)
    d = model.distance_to_border(a.lon, a.lat)
    print(d.describe(country.name))
    print(f"(check with Geod.inv from the country projection: {d.check_km:,.1f} km)")


def cmd_list(a):
    from . import data
    if a.what == "countries":
        for code, name in data.list_countries(a.filter):
            print(f"{code}  {name}")
    else:
        for c in data.list_cities(a.filter, limit=a.limit):
            print(f"{c.name:30s} {c.country}  {c.lat:8.3f} {c.lon:9.3f}  pop {c.pop:>11,}")


def cmd_terrain(a):
    from .spec import Spec
    country = {"name": a.country, "border": a.border, "parts": a.parts, "rings_out_km": _floats(a.rings),
               "rings_in_km": _floats(a.inner)}
    terrain = {"style": a.style}
    for k in ("exaggeration", "height_scale", "line_count", "azimuth", "altitude", "view_elev", "view_azim"):
        v = getattr(a, k)
        if v is not None:
            terrain[k] = v
    if a.source:
        terrain["source"] = a.source
    opts = _opts(a)
    opts["pad_km"] = a.pad_km
    if a.style in ("ridgeline", "tilted3d", "pyvista"):
        opts["margin"] = 0.0
    sub = {"ridgeline": "ridgeline elevation · ETOPO", "tilted3d": None, "hillshade": "shaded relief"}.get(a.style)
    spec = Spec.from_dict({"title": a.title or a.country, "subtitle": a.subtitle or sub or "", "theme": a.theme,
                           "projection": a.projection, "scale": a.scale, "country": country,
                           "points": [{"name": n} for n in (a.point or [])],
                           "terrain": terrain, "options": opts})
    if a.orbit:
        from .render_terrain import render_tilted3d, build_scene
        from .styles import get_theme, register_fonts
        register_fonts()
        sc = build_scene(spec, size_in=opts["size_in"])
        print("wrote", *render_tilted3d(sc, get_theme(a.theme), [], opts["size_in"], min(a.dpi, 100), orbit_gif=a.orbit))
        return
    for w in _write(spec, a.output or [f"out/{a.country.lower().replace(' ', '_')}_{a.style}.png"]):
        print("wrote", w)


def cmd_animate(a):
    from .animate import animate_rings
    from .spec import Spec
    spec = Spec.load(a.spec)
    out = a.output[0] if a.output else f"out/{Path(a.spec).stem}.gif"
    print("wrote", animate_rings(spec, out, seconds=a.seconds, fps=a.fps, dpi=a.dpi))


def build_parser():
    ap = argparse.ArgumentParser(prog="geoplots", description="Offline maps of distances, border rings and terrain.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("render", help="render one or more TOML map specs")
    p.add_argument("specs", nargs="+")
    p.add_argument("-o", "--output", action="append")
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser("rings", help="quick distance-from-border rings")
    p.add_argument("--country", required=True)
    p.add_argument("--rings", default="100,250,500", help="outward rings, km, comma-separated")
    p.add_argument("--inner", default="", help="inward rings, km")
    p.add_argument("--border", default="full", choices=["full", "land", "coast"])
    p.add_argument("--parts", default="all", choices=["all", "mainland"])
    p.add_argument("--ring-style", default="gradient", choices=["gradient", "lines", "bands"])
    p.add_argument("--accurate", action="store_true", help="piecewise local-AEQD buffering (large countries)")
    p.add_argument("--pov", choices=["default", "ind"], help="boundary point of view (India defaults to ind)")
    p.add_argument("--point", action="append", help="add a named place (repeatable)")
    _common(p)
    p.set_defaults(fn=cmd_rings)

    p = sub.add_parser("distance", help="geodesic distance between places (names or 'lat,lon')")
    p.add_argument("places", nargs="+")
    _common(p)
    p.set_defaults(fn=cmd_distance)

    p = sub.add_parser("near", help="distance from a point to a country's border")
    p.add_argument("--lat", type=float, required=True)
    p.add_argument("--lon", type=float, required=True)
    p.add_argument("--country", required=True)
    p.add_argument("--border", default="full", choices=["full", "land", "coast"])
    p.add_argument("--parts", default="all", choices=["all", "mainland"])
    p.add_argument("--scale", default="10m")
    p.add_argument("--accurate", action="store_true")
    p.add_argument("--pov", choices=["default", "ind"])
    p.set_defaults(fn=cmd_near)

    p = sub.add_parser("list", help="list countries or cities")
    p.add_argument("what", choices=["countries", "cities"])
    p.add_argument("--filter")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("terrain", help="quick terrain map")
    p.add_argument("--country", required=True)
    p.add_argument("--style", default="hillshade", choices=["ridgeline", "hillshade", "tilted3d", "pyvista"])
    p.add_argument("--border", default="full", choices=["full", "land", "coast"])
    p.add_argument("--parts", default="all", choices=["all", "mainland"])
    p.add_argument("--rings", default="")
    p.add_argument("--inner", default="")
    p.add_argument("--point", action="append")
    p.add_argument("--exaggeration", type=float)
    p.add_argument("--height-scale", dest="height_scale", type=float)
    p.add_argument("--line-count", dest="line_count", type=int)
    p.add_argument("--azimuth", type=float)
    p.add_argument("--altitude", type=float)
    p.add_argument("--view-elev", dest="view_elev", type=float)
    p.add_argument("--view-azim", dest="view_azim", type=float)
    p.add_argument("--pad-km", dest="pad_km", type=float, default=100)
    p.add_argument("--source", help="force an elevation .npz file")
    p.add_argument("--orbit", help="tilted3d: write an orbit GIF here")
    _common(p)
    p.set_defaults(fn=cmd_terrain)

    p = sub.add_parser("animate", help="GIF of rings growing (or a tilted3d orbit)")
    p.add_argument("spec")
    p.add_argument("-o", "--output", action="append")
    p.add_argument("--seconds", type=float, default=3.0)
    p.add_argument("--fps", type=int, default=20)
    p.add_argument("--dpi", type=int, default=80)
    p.set_defaults(fn=cmd_animate)
    return ap


def main(argv=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    warnings.filterwarnings("default", category=UserWarning, module="geoplots")
    try:
        a.fn(a)
    except LookupError_ as e:
        sys.exit(f"error: {e}")
    except (KeyError, ValueError, FileNotFoundError) as e:
        sys.exit(f"error: {e.args[0] if e.args else e}")


if __name__ == "__main__":
    main()
