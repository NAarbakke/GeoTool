"""Map spec: parsed from TOML or built from CLI arguments."""
from __future__ import annotations

import copy
import sys
from dataclasses import dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

DEFAULT_OPTIONS = {
    "show_cities_min_pop": None,      # None → automatic by extent
    "show_states": False,
    "graticule": True,
    "scale_bar": True,
    "north_arrow": False,
    "dpi": 200,
    "size_in": [10, 10],
    "ring_label_bearing": 225,        # SW
    "lakes": True,
    "rivers": False,
    "legend": True,
    "credit": True,
    "accurate": False,
    "pov": "auto",                    # auto | default | ind
    "margin": 0.08,
    "pad_km": 0,                      # extra view padding around the country
}


@dataclass
class Spec:
    title: str = ""
    subtitle: str = ""
    theme: str = "midnight"
    output: list = field(default_factory=list)
    scale: str = "auto"
    projection: str = "auto"
    country: dict | None = None
    points: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    options: dict = field(default_factory=lambda: dict(DEFAULT_OPTIONS))
    terrain: dict | None = None
    panels: list = field(default_factory=list)   # [[panels]]: per-panel overrides of [country]
    center: list | None = None                    # optional [lon, lat] for the view centre
    source: Path | None = None

    @classmethod
    def from_dict(cls, d: dict, source: Path | None = None) -> "Spec":
        d = copy.deepcopy(d)
        opts = dict(DEFAULT_OPTIONS)
        opts.update(d.pop("options", {}) or {})
        out = d.pop("output", [])
        if isinstance(out, str):
            out = [out]
        known = {f for f in cls.__dataclass_fields__}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"Unknown keys in spec: {', '.join(sorted(unknown))}")
        s = cls(**d, output=out, options=opts, source=source)
        if s.country is not None:
            c = s.country
            for k in ("rings_out_km", "rings_in_km"):
                c[k] = [float(x) for x in c.get(k, [])]
            c.setdefault("border", "full")
            c.setdefault("parts", "all")
            c.setdefault("ring_style", "gradient")
        for p in s.points:
            if "name" not in p and not ("lat" in p and "lon" in p):
                raise ValueError("Each [[points]] needs a name or lat/lon")
        for ln in s.lines:
            if "from" not in ln or "to" not in ln:
                raise ValueError("Each [[lines]] needs from and to")
        if s.terrain is not None:
            s.terrain.setdefault("style", "hillshade")
        return s

    @classmethod
    def load(cls, path) -> "Spec":
        path = Path(path)
        with open(path, "rb") as f:
            return cls.from_dict(tomllib.load(f), source=path)

    def panel_specs(self) -> list["Spec"]:
        """One spec per panel (side-by-side variants); a plain spec is one panel."""
        if not self.panels:
            return [self]
        out = []
        for p in self.panels:
            s = copy.deepcopy(self)
            s.panels = []
            p = dict(p)
            s.title = p.pop("title", self.title)
            s.subtitle = p.pop("subtitle", "")
            if s.country is not None:
                s.country.update(p)
            out.append(s)
        return out

    @property
    def has_terrain(self) -> bool:
        return bool(self.terrain) and self.terrain.get("style", "none") != "none"
