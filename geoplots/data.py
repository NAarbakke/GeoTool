"""Load the bundled Natural Earth layers and look up countries and cities by name or code.

Everything is read from ``data/naturalearth`` next to the package. Parsed layers are cached
per process, so repeated lookups are cheap.
"""
from __future__ import annotations

import difflib
import json
import os
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import shapely
from shapely.geometry import shape
from shapely.ops import unary_union


def _find_root() -> Path:
    env = os.environ.get("GEOPLOTS_HOME")
    candidates = [Path(env)] if env else []
    here = Path(__file__).resolve().parent
    candidates += [here.parent, Path.cwd(), *Path.cwd().parents]
    for c in candidates:
        if (c / "data" / "naturalearth").is_dir():
            return c
    raise FileNotFoundError(
        "Cannot find data/naturalearth. Run from the GeoPlots folder or set GEOPLOTS_HOME.")


ROOT = _find_root()
NE = ROOT / "data" / "naturalearth"
VENDOR = ROOT / "vendor"
SCALES = ("110m", "50m", "10m")
POV_IND = NE / "pov" / "10m_admin_0_countries_ind.geojson"


class LookupError_(LookupError):
    """A place name or code that could not be resolved (message includes suggestions)."""


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return " ".join(s.lower().replace(".", " ").replace("-", " ").split())


def layer_path(scale: str, layer: str) -> Path:
    """Path of a layer, falling back to the next-coarser scale when a scale lacks it (10m → 50m)."""
    order = ["10m", "50m", "110m"]
    start = order.index(scale) if scale in order else 1
    for s in order[start:]:
        p = NE / s / f"{layer}.geojson"
        if p.exists():
            return p
    raise FileNotFoundError(f"Layer {layer!r} not found at scale {scale} or coarser")


@lru_cache(maxsize=64)
def _read(path: str) -> tuple:
    feats = json.loads(Path(path).read_text(encoding="utf-8"))["features"]
    out = []
    for f in feats:
        g = f.get("geometry")
        if not g:
            continue
        geom = shape(g)
        if not geom.is_valid:
            geom = shapely.make_valid(geom)
        out.append((f["properties"], geom))
    return tuple(out)


def load_layer(scale: str, layer: str) -> tuple:
    """Return a tuple of (properties, shapely geometry) for a Natural Earth layer."""
    return _read(str(layer_path(scale, layer)))


def countries_path(scale: str, pov: str = "default") -> Path:
    if pov and pov.lower() in ("ind", "india"):
        return POV_IND
    return layer_path(scale, "admin_0_countries")


def load_countries(scale: str, pov: str = "default") -> tuple:
    return _read(str(countries_path(scale, pov)))


@dataclass
class Country:
    code: str
    name: str
    geom: object                     # lon/lat (Multi)Polygon, dissolved
    props: dict = field(repr=False, default_factory=dict)
    pov: str = "default"
    scale: str = "50m"


@dataclass
class City:
    name: str
    country: str
    lat: float
    lon: float
    pop: int = 0


def country_pov_default(code: str) -> str:
    """India is drawn with India's official boundary depiction unless overridden."""
    return "ind" if code == "IND" else "default"


def _country_index(scale: str, pov: str):
    idx: dict[str, str] = {}
    for p, _ in load_countries(scale, pov):
        code = p["ADM0_A3"]
        for k in ("ADM0_A3", "ISO_A3", "ADM0_A3_US", "SOV_A3"):
            v = p.get(k)
            if v and v != "-99" and (k != "SOV_A3" or v == code):
                idx.setdefault(_norm(v), code)
        for k in ("NAME", "NAME_LONG", "ADMIN", "FORMAL_EN", "NAME_SORT", "NAME_ALT", "GEOUNIT", "BRK_NAME"):
            v = p.get(k)
            if v and v != "-99":
                idx.setdefault(_norm(v), code)
    return idx


def resolve_country_code(query: str, scale: str = "50m") -> str:
    idx = _country_index(scale, "default")
    q = _norm(query)
    if q in idx:
        return idx[q]
    names = sorted({k for k in idx if len(k) > 3})
    sugg = difflib.get_close_matches(q, names, n=5, cutoff=0.6)
    hint = f" Did you mean: {', '.join(s.title() for s in sugg)}?" if sugg else ""
    raise LookupError_(f"Unknown country {query!r}.{hint}")


def find_country(query: str, scale: str = "50m", pov: str | None = None) -> Country:
    """Find a country by name or code. ``pov=None`` picks India's official depiction for IND."""
    code = resolve_country_code(query, scale)
    pov = country_pov_default(code) if pov in (None, "auto") else pov
    feats = [(p, g) for p, g in load_countries(scale, pov) if p["ADM0_A3"] == code]
    if not feats:   # e.g. POV file uses a different code set
        feats = [(p, g) for p, g in load_countries(scale, "default") if p["ADM0_A3"] == code]
        pov = "default"
    geom = unary_union([g for _, g in feats])
    p = feats[0][0]
    return Country(code=code, name=p.get("NAME") or p.get("ADMIN"), geom=geom, props=dict(p),
                   pov=pov, scale="10m" if pov == "ind" else scale)


def neighbours_layer(scale: str, pov: str = "default") -> tuple:
    return load_countries(scale, pov)


def list_countries(filter_text: str | None = None, scale: str = "50m") -> list[tuple[str, str]]:
    rows = sorted({(p["ADM0_A3"], p["NAME"]) for p, _ in load_countries(scale)}, key=lambda r: r[1])
    if filter_text:
        f = _norm(filter_text)
        rows = [r for r in rows if f in _norm(r[1]) or f in _norm(r[0])]
    return rows


@lru_cache(maxsize=4)
def _cities(scale: str = "10m") -> tuple:
    out = []
    for p, g in load_layer(scale, "populated_places_simple"):
        out.append(City(name=p["name"], country=p["adm0_a3"], lat=float(p["latitude"]),
                        lon=float(p["longitude"]), pop=int(p.get("pop_max") or 0)))
        out[-1]._keys = {_norm(p["name"]), _norm(p.get("nameascii") or ""), _norm(p.get("namealt") or "")} - {""}
    return tuple(out)


def find_city(query: str) -> City:
    """Find a city in the 10m populated places. Accepts 'Name' or 'Name, Country' (name or code).

    Among same-named places the most populous wins (London → London, GBR).
    """
    country = None
    q = query
    if "," in query:
        q, c = (s.strip() for s in query.rsplit(",", 1))
        try:
            country = resolve_country_code(c)
        except LookupError:
            q = query
    nq = _norm(q)
    cities = _cities("10m")
    hits = [c for c in cities if nq in c._keys and (country is None or c.country == country)]
    if hits:
        return max(hits, key=lambda c: c.pop)
    names = sorted({k for c in cities for k in c._keys})
    sugg = difflib.get_close_matches(nq, names, n=5, cutoff=0.7)
    hint = f" Did you mean: {', '.join(s.title() for s in sugg)}?" if sugg else ""
    raise LookupError_(f"Unknown place {query!r}.{hint} You can also give lat/lon.")


def list_cities(filter_text: str | None = None, limit: int = 50) -> list[City]:
    cities = sorted(_cities("10m"), key=lambda c: -c.pop)
    if filter_text:
        f = _norm(filter_text)
        cities = [c for c in cities if any(f in k for k in c._keys) or f == _norm(c.country)]
    return cities[:limit]


def cities_with_min_pop(min_pop: int, scale: str = "10m") -> list[City]:
    return [c for c in _cities(scale) if c.pop >= min_pop]
