"""Offline tests for GeoPlots. Run: pytest -q"""
from __future__ import annotations

import logging
import math
import re
from pathlib import Path

import numpy as np
import pytest
import shapely
from shapely.geometry import Point

from geoplots import data, geo, terrain
from geoplots.spec import Spec

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "configs" / "examples").glob("*.toml"))
# literal URLs allowed in the HTML: SVG namespace, attribution/licence text in the vendored libraries
ALLOWED_URLS = ("http://www.w3.org/2000/svg", "https://leafletjs.com",
                "https://github.com/babel/babel/blob/main/packages/babel-helpers/LICENSE")


# ---------------------------------------------------------------- geodesy
def test_delhi_mumbai():
    m = geo.measure((77.21, 28.61), (72.88, 19.08))
    assert abs(m.km - 1144) <= 5


def test_london_new_york():
    m = geo.measure((-0.1276, 51.5072), (-74.006, 40.7128))
    assert abs(m.km - 5585) <= 5


def test_arc_endpoints_and_length():
    a, b = (-0.1276, 51.5072), (139.75, 35.69)
    c = geo.arc(a, b)
    assert 66 <= len(c) <= 130
    assert np.allclose(c[0], a) and np.allclose(c[-1][1], b[1])
    seg = sum(geo.GEOD.inv(*p, *q)[2] for p, q in zip(c[:-1], c[1:])) / 1000
    assert abs(seg - geo.measure(a, b).km) < 1


def test_split_antimeridian():
    c = geo.arc((174.76, -36.85), (-118.24, 34.05))       # Auckland → Los Angeles
    parts = geo.split_antimeridian(c)
    assert len(parts) == 2
    for p in parts:
        assert np.all(np.abs(np.diff(p[:, 0])) < 10)
        assert p[:, 0].min() >= -180 - 1e-9 and p[:, 0].max() <= 180 + 1e-9


def _circle_country(lon, lat, r_km):
    crs = geo.aeqd(lon, lat)
    circ_m = Point(0, 0).buffer(r_km * 1000, quad_segs=256)
    circ_ll = geo.tx(circ_m, geo.transformer(crs, 4326))
    return data.Country(code="TST", name="Test circle", geom=circ_ll)


def test_buffer_area_matches_analytic():
    r, d = 200.0, 100.0
    country = _circle_country(10.0, 50.0, r)
    model = geo.BorderModel.build(country, "full", "all")
    out_m = model.outward(d)
    out_ll = geo.aeqd_to_lonlat(out_m, model.crs, model.lon0, densify_m=5_000)
    area = geo.geodesic_area_km2(out_ll)
    R = geo.R_EARTH / 1000
    analytic = 2 * math.pi * R ** 2 * (1 - math.cos((r + d) / R))   # spherical cap
    assert abs(area - analytic) / analytic < 0.01


def test_accurate_buffer_matches_too():
    country = _circle_country(10.0, 50.0, 200.0)
    model = geo.BorderModel.build(country, "full", "all", accurate=True)
    out_ll = geo.aeqd_to_lonlat(model.outward(100), model.crs, model.lon0, densify_m=5_000)
    R = geo.R_EARTH / 1000
    analytic = 2 * math.pi * R ** 2 * (1 - math.cos(300 / R))
    assert abs(geo.geodesic_area_km2(out_ll) - analytic) / analytic < 0.01


def test_inward_distance_nagpur():
    india = data.find_country("India", "50m")
    model = geo.BorderModel.build(india, "full", "all")
    d = model.distance_to_border(79.09, 21.15)
    assert d.inside and d.km > 0
    # the nearest point lies on the boundary
    p = Point(geo.transformer(4326, model.crs).transform(d.nearest_lon, d.nearest_lat))
    assert model.ring_poly_m.boundary.distance(p) < 100      # metres
    assert abs(d.km - d.check_km) < 1.0
    # and it really is the nearest: no densified boundary vertex is closer
    ll = model.border_lonlat()
    pts = shapely.get_coordinates(ll)[::5]
    dists = geo.GEOD.inv(np.full(len(pts), 79.09), np.full(len(pts), 21.15), pts[:, 0], pts[:, 1])[2] / 1000
    assert d.km <= dists.min() + 0.5


def test_inward_rings_shrink():
    model = geo.BorderModel.build(data.find_country("Switzerland", "10m"), "land", "all")
    rings = model.rings([], [10, 20, 40])
    pcts = [r.pct_remaining for r in rings]
    assert pcts == sorted(pcts, reverse=True) and 0 < pcts[-1] < pcts[0] < 100


def test_india_pov_default():
    india = data.find_country("IND")
    assert india.pov == "ind"
    assert data.find_country("IND", pov="default").pov == "default"


def test_lookup_suggestions():
    with pytest.raises(LookupError) as e:
        data.find_country("Jappan")
    assert "Japan" in str(e.value)
    with pytest.raises(LookupError) as e:
        data.find_city("Mumbay")
    assert "Mumbai" in str(e.value)
    assert data.find_city("London").country == "GBR"


# ---------------------------------------------------------------- antimeridian rendering
def _max_jump(segs, width):
    worst = 0.0
    for s in segs:
        s = np.asarray(s)
        s = s[np.isfinite(s).all(1)]
        if len(s) > 1:
            worst = max(worst, float(np.abs(np.diff(s[:, 0])).max()) / width)
    return worst


def test_fiji_no_streaks():
    from geoplots.scene import build_scene
    spec = Spec.from_dict({"title": "Fiji", "theme": "atlas", "country": {"name": "Fiji", "rings_out_km": [100, 250]}})
    sc = build_scene(spec)
    w = sc.view[2] - sc.view[0]
    segs = [np.asarray(l.coords) for r in sc.rings for l in geo.iter_lines(r.outline)]
    segs += [np.asarray(l.coords) for l in geo.iter_lines(sc.country_xy)]
    segs += [np.asarray(l.coords) for _, g in sc.layers["countries"] for l in geo.iter_lines(g)]
    assert _max_jump(segs, w) < 0.3
    # and the lon/lat GeoJSON used by the HTML is continuous too
    from geoplots.render_web import to_ll
    for r in sc.rings:
        g = to_ll(sc, r.outline)
        for l in geo.iter_lines(g):
            assert np.abs(np.diff(np.asarray(l.coords)[:, 0])).max() < 30


@pytest.mark.parametrize("proj", ["auto", "robinson", "mercator"])
def test_auckland_los_angeles_no_streaks(proj):
    from geoplots.scene import build_scene
    spec = Spec.from_dict({"title": "AKL-LAX", "projection": proj,
                           "points": [{"name": "Auckland"}, {"name": "Los Angeles"}],
                           "lines": [{"from": "Auckland", "to": "Los Angeles"}]})
    sc = build_scene(spec)
    w = sc.view[2] - sc.view[0]
    assert _max_jump(sc.arcs[0].parts_xy, w) < 0.3
    segs = [np.asarray(l.coords) for _, g in sc.layers["countries"] for l in geo.iter_lines(g)]
    assert _max_jump(segs, w) < 0.5


# ---------------------------------------------------------------- terrain
def test_everest_and_sea():
    dem = terrain.load_dem(str(ROOT / "data/elevation/world_etopo1_10arcmin.npz"))
    assert float(dem.sample(86.925, 27.988)) > 4500
    assert float(dem.sample(-30.0, 0.0)) < 0          # mid-Atlantic
    assert float(dem.sample(150.0, 20.0)) < 0         # Pacific
    assert float(dem.sample(179.99, -17.0)) == pytest.approx(float(dem.sample(-180.01, -17.0)), abs=200)


def test_resolution_never_finer_than_source():
    dem = terrain.load_dem()
    assert terrain.choose_resolution(200_000, 200_000, 4000, dem) >= dem.res_m


@pytest.mark.parametrize("country", ["India", "Switzerland"])
@pytest.mark.parametrize("style", ["ridgeline", "hillshade", "tilted3d"])
def test_terrain_styles_render(tmp_path, country, style):
    from geoplots.render_static import render
    spec = Spec.from_dict({"title": country, "theme": "midnight",
                           "country": {"name": country, "rings_out_km": [50]},
                           "terrain": {"style": style, "line_count": 40},
                           "options": {"dpi": 50, "size_in": [6, 5], "pad_km": 50}})
    out = render(spec, [str(tmp_path / f"{country}_{style}.png")])
    assert out and out[0].stat().st_size > 5_000


# ---------------------------------------------------------------- example configs
def _no_findfont(caplog):
    return not [r for r in caplog.records if "findfont" in r.getMessage()]


@pytest.mark.parametrize("cfg", EXAMPLES, ids=[p.stem for p in EXAMPLES])
def test_example_renders_png_and_html(cfg, tmp_path, caplog):
    from geoplots.render_static import render
    from geoplots.render_web import network_fetches, render_html
    caplog.set_level(logging.WARNING, logger="matplotlib.font_manager")
    spec = Spec.load(cfg)
    spec.options["dpi"] = 60
    png = render(spec, [str(tmp_path / f"{cfg.stem}.png")])
    assert png and png[0].stat().st_size > 5_000
    html_path = render_html(spec, tmp_path / f"{cfg.stem}.html")
    html = html_path.read_text(encoding="utf-8")
    assert not network_fetches(html)
    urls = set(re.findall(r"https?://[^\s\"'<>)]+", html))
    assert all(u.startswith(ALLOWED_URLS) for u in urls), urls - set(ALLOWED_URLS)
    assert html_path.stat().st_size < 5_000_000
    assert _no_findfont(caplog)


def test_cli_near(capsys):
    from geoplots.__main__ import main
    main(["near", "--lat", "26.9", "--lon", "70.9", "--country", "IND"])
    out = capsys.readouterr().out
    assert "inside India" in out and "km" in out


def test_antimeridian_split_country_is_fused():
    """Russia's Chukotka is split at ±180 in Natural Earth; 'mainland' must keep both halves."""
    model = geo.BorderModel.build(data.find_country("Russia", "110m"), "full", "mainland")
    tip = Point(geo.transformer(4326, model.crs).transform(-175.0, 66.5))   # east of the antimeridian
    assert model.ring_poly_m.contains(tip)


@pytest.mark.parametrize("theme", ["midnight", "paper", "neon", "atlas", "mono", "forsvaret", "forsvaret_natt"])
def test_every_theme_renders(tmp_path, theme):
    from geoplots.render_static import render
    from geoplots.styles import THEMES
    assert theme in THEMES
    spec = Spec.from_dict({"title": theme, "theme": theme,
                           "country": {"name": "Norway", "parts": "mainland", "rings_out_km": [50, 150]},
                           "points": [{"name": "Oslo"}, {"name": "Bergen"}], "lines": [{"from": "Oslo", "to": "Bergen"}],
                           "options": {"dpi": 50, "size_in": [5, 6]}})
    assert render(spec, [str(tmp_path / f"{theme}.png")])[0].stat().st_size > 5_000


def test_forsvaret_palette_exact():
    """The Forsvaret themes use only colours from 'Forsvarets farger'."""
    from geoplots.styles import FORSVARET, THEMES
    palette = {v.lower() for v in FORSVARET.values()}
    assert len(palette) == 21
    for name in ("forsvaret", "forsvaret_natt"):
        for k, v in THEMES[name].items():
            vals = v if isinstance(v, list) else [v]
            for c in vals:
                if isinstance(c, str) and c.startswith("#"):
                    assert c[:7].lower() in palette, (name, k, c)
