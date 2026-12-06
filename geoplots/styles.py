"""Themes (plain dicts) and font registration.

A theme is a dict of colours, widths and flags. To add one, copy an entry in ``THEMES``, change
the values, and give it a new key. Colours are any matplotlib colour string; colormaps are either
a matplotlib name or a list of colours.
"""
from __future__ import annotations

import logging
import warnings

import matplotlib
from matplotlib import font_manager as fm
from matplotlib.colors import LinearSegmentedColormap, to_rgba

from .data import VENDOR

# Forsvaret colour palette ("Forsvarets farger", visuals/FARGEPALETT). Exact hex values from the PDF.
FORSVARET = {
    # hovedfarger (primary)
    "sort": "#191B21", "lys_gronn": "#F1F2F0", "gronn": "#C6C7C4", "lys_bla": "#E2E6E9",
    "beige": "#E3DDD8", "lys_gra": "#F5F7F8", "lys_beige": "#EDE9E8", "gul": "#EFBD4E",
    # støttefarger (supporting)
    "deep_ocean": "#123C69", "sea": "#557A95", "sky": "#7BB2CB", "light_sky": "#ABD8F9",
    "soil": "#8D5F5F", "earth": "#BD9090", "koral": "#EE8C8C", "dusk": "#FCC7C7",
    "teal": "#254E58", "seagreen": "#457E8C", "freshwater": "#88BDBC", "cold_breeze": "#CDF1E9",
    "lavender": "#D9C3DA",
}
F = FORSVARET

FONT_BODY = "Inter"
FONT_DISPLAY = "Inter Display"
_registered = False


def register_fonts() -> None:
    """Register the vendored Inter fonts. Never relies on system fonts."""
    global _registered
    if _registered:
        return
    fonts = sorted((VENDOR / "fonts").glob("*.ttf"))
    if not fonts:
        raise FileNotFoundError(f"No fonts in {VENDOR / 'fonts'}")
    for f in fonts:
        fm.fontManager.addfont(str(f))
    matplotlib.rcParams["font.family"] = FONT_BODY
    matplotlib.rcParams["font.sans-serif"] = [FONT_BODY, FONT_DISPLAY]
    matplotlib.rcParams["svg.fonttype"] = "none"
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["axes.unicode_minus"] = False
    logging.getLogger("matplotlib.font_manager").setLevel(logging.WARNING)
    _registered = True


BASE = {
    "label": "",
    "bg": "#ffffff", "ocean": "#ffffff", "land": None,
    "neighbour": "#eeeeee", "neighbour_edge": "#bbbbbb", "neighbour_lw": 0.5,
    "country": "#dddddd", "country_edge": "#333333", "country_lw": 1.2,
    "border_highlight": "#000000",      # land/coast border drawn on top when border != full
    "lakes": None, "rivers": None, "rivers_lw": 0.4,
    "states_edge": "#999999",
    "graticule": "#00000022", "graticule_lw": 0.4,
    "ring_cmap": "plasma", "ring_cmap_range": (0.15, 0.85),
    "ring_ls": (0, (4, 3)), "ring_lw": 1.2, "band_alpha": 0.10, "bands_alpha": 0.22,
    "ring_in_ls": (0, (1.5, 2.5)),
    "ring_label_bg": None,                 # None → use halo
    "glow": False, "glow_passes": ((5.0, 0.08), (2.5, 0.2), (1.0, 1.0)),
    "line": "#ff4d6d", "line_lw": 1.8,
    "point": "#ff4d6d", "point_edge": "#ffffff",
    "city": "#555555", "city_label": "#333333",
    "label": "#111111", "label_halo": "#ffffff",
    "title": "#111111", "subtitle": "#555555", "credit": "#888888",
    "title_weight": "bold", "title_font": FONT_DISPLAY,
    "legend_bg": "#ffffffdd", "legend_text": "#222222",
    # terrain
    "terrain_land": ["#2f5d50", "#7a9a5a", "#c9b77d", "#a8754e", "#f4f1ea"],
    "terrain_sea": ["#0b1f3a", "#1d4e7a", "#5a8fbf"],
    "terrain_overlay": "#ffffff", "terrain_border": "#ffd166", "terrain_line": "#ff4d6d",
    "terrain_halo": "#000000aa",
    "tilted_sea": "#14304a", "tilted_bg": "#0b1020", "tilted_text": "#ffffff", "tilted_subtext": "#9aa3b8",
    "ridge_bg": "#0d0d12", "ridge_line": "#f2efe6", "ridge_sea_alpha": 0.18, "ridge_text": "#f2efe6",
    "ridge_subtext": "#8a877f",
}

THEMES: dict[str, dict] = {
    "midnight": {
        **BASE, "label": "Midnight",
        "bg": "#0b1020", "ocean": "#0b1020",
        "neighbour": "#151c33", "neighbour_edge": "#2a3557",
        "country": "#22305a", "country_edge": "#9fb3ff", "country_lw": 1.4,
        "border_highlight": "#ffd166",
        "lakes": "#0b1020", "rivers": "#1d2a52", "states_edge": "#33406a",
        "graticule": "#ffffff14",
        "ring_cmap": "plasma", "ring_label_bg": "#0b1020",
        "glow": True, "line": "#5ef2ff", "line_lw": 1.6, "point": "#5ef2ff", "point_edge": "#ffffff",
        "city": "#8b96b8", "city_label": "#c6cde6",
        "label": "#ffffff", "label_halo": "#0b1020",
        "title": "#ffffff", "subtitle": "#9aa3b8", "credit": "#5d6788",
        "legend_bg": "#0b1020dd", "legend_text": "#e6e9f5",
        "terrain_overlay": "#ffffff", "terrain_border": "#ffd166", "terrain_line": "#ff4d6d",
        "tilted_bg": "#0b1020", "tilted_sea": "#14304a", "ridge_bg": "#0d0d12",
    },
    "paper": {
        **BASE, "label": "Paper",
        "bg": "#f4efe4", "ocean": "#e9e2d2", "land": "#f8f4ea",
        "neighbour": "#efe8d9", "neighbour_edge": "#b7ab95", "neighbour_lw": 0.4,
        "country": "#fbf8f1", "country_edge": "#3d352b", "country_lw": 0.9,
        "border_highlight": "#8c3b2a",
        "lakes": "#e9e2d2", "rivers": "#cfc4ad", "rivers_lw": 0.3, "states_edge": "#cbbfa8",
        "graticule": "#7a6e5a22", "graticule_lw": 0.3,
        "ring_cmap": ["#8c3b2a", "#a7714f", "#7d7a6a"], "ring_cmap_range": (0.0, 1.0),
        "ring_ls": (0, (3, 2.5)), "ring_lw": 0.7, "band_alpha": 0.05, "bands_alpha": 0.10,
        "line": "#8c3b2a", "line_lw": 1.1, "point": "#8c3b2a", "point_edge": "#f4efe4",
        "city": "#6b6152", "city_label": "#4a4237",
        "label": "#2b2620", "label_halo": "#f4efe4",
        "title": "#2b2620", "subtitle": "#7a6e5a", "credit": "#9b8f7a", "title_weight": "semibold",
        "legend_bg": "#f4efe4ee", "legend_text": "#2b2620",
        "terrain_land": ["#e9e2d2", "#d8cfb9", "#bfae8c", "#9c8667", "#f8f4ea"],
        "terrain_sea": ["#c9c1ae", "#d9d1bf", "#e9e2d2"],
        "terrain_overlay": "#3d352b", "terrain_border": "#8c3b2a", "terrain_line": "#8c3b2a",
        "terrain_halo": "#f4efe4cc",
        "tilted_bg": "#f4efe4", "tilted_sea": "#d9d1bf", "tilted_text": "#2b2620", "tilted_subtext": "#7a6e5a",
        "ridge_bg": "#f4efe4", "ridge_line": "#2b2620", "ridge_sea_alpha": 0.15,
        "ridge_text": "#2b2620", "ridge_subtext": "#7a6e5a",
    },
    "neon": {
        **BASE, "label": "Neon",
        "bg": "#05030a", "ocean": "#05030a",
        "neighbour": "#0e0a1a", "neighbour_edge": "#2a1f4a",
        "country": "#140c26", "country_edge": "#ff2bd6", "country_lw": 1.3,
        "border_highlight": "#ff2bd6",
        "lakes": "#05030a", "rivers": "#1a1033", "states_edge": "#2a1f4a",
        "graticule": "#7a5cff18",
        "ring_cmap": ["#ff2bd6", "#a64dff", "#00f0ff"], "ring_cmap_range": (0.0, 1.0),
        "ring_ls": "-", "ring_lw": 1.0, "band_alpha": 0.07, "bands_alpha": 0.14,
        "ring_label_bg": "#05030a",
        "glow": True, "glow_passes": ((7.0, 0.06), (3.5, 0.16), (1.0, 1.0)),
        "line": "#00f0ff", "line_lw": 1.5, "point": "#00f0ff", "point_edge": "#ffffff",
        "city": "#8f7bd6", "city_label": "#d8ccff",
        "label": "#ffffff", "label_halo": "#05030a",
        "title": "#ffffff", "subtitle": "#c08cff", "credit": "#5a4a85",
        "legend_bg": "#05030add", "legend_text": "#f0e8ff",
        "terrain_land": ["#1a0b2e", "#3b1a6b", "#7a2bb3", "#ff2bd6", "#ffd1f5"],
        "terrain_sea": ["#020108", "#05030a", "#0a1430"],
        "terrain_overlay": "#00f0ff", "terrain_border": "#ff2bd6", "terrain_line": "#00f0ff",
        "tilted_bg": "#05030a", "tilted_sea": "#0a0618", "ridge_bg": "#05030a", "ridge_line": "#ff6be4",
        "ridge_text": "#ffffff", "ridge_subtext": "#c08cff",
    },
    "atlas": {
        **BASE, "label": "Atlas",
        "bg": "#fbf9f3", "ocean": "#cfe3ef", "land": "#efe7d4",
        "neighbour": "#ece3cd", "neighbour_edge": "#a89a7c",
        "country": "#f7efd8", "country_edge": "#7a4b2a", "country_lw": 1.2,
        "border_highlight": "#b0302a",
        "lakes": "#cfe3ef", "rivers": "#8fb8d4", "rivers_lw": 0.5, "states_edge": "#c8b994",
        "graticule": "#5d87a655", "graticule_lw": 0.4,
        "ring_cmap": "YlOrRd_r", "ring_cmap_range": (0.1, 0.7),
        "ring_ls": (0, (5, 3)), "ring_lw": 1.1, "band_alpha": 0.12, "bands_alpha": 0.2,
        "line": "#b0302a", "line_lw": 1.8, "point": "#b0302a", "point_edge": "#ffffff",
        "city": "#4d4436", "city_label": "#2e2820",
        "label": "#1e1a14", "label_halo": "#fbf9f3",
        "title": "#1e2a36", "subtitle": "#55677a", "credit": "#7f8c99",
        "legend_bg": "#fbf9f3ee", "legend_text": "#1e2a36",
        "terrain_land": ["#a9c79a", "#d9d6a6", "#d2b685", "#b08860", "#f6f2ea"],
        "terrain_sea": ["#8ab4d0", "#b3d1e4", "#cfe3ef"],
        "terrain_overlay": "#1e1a14", "terrain_border": "#b0302a", "terrain_line": "#b0302a",
        "terrain_halo": "#fbf9f3cc",
        "tilted_bg": "#fbf9f3", "tilted_sea": "#b3d1e4", "tilted_text": "#1e2a36", "tilted_subtext": "#55677a",
        "ridge_bg": "#fbf9f3", "ridge_line": "#1e2a36", "ridge_text": "#1e2a36", "ridge_subtext": "#55677a",
    },
    "mono": {
        **BASE, "label": "Mono",
        "bg": "#ffffff", "ocean": "#e9e9e9", "land": "#ffffff",
        "neighbour": "#f4f4f4", "neighbour_edge": "#9a9a9a",
        "country": "#ffffff", "country_edge": "#111111", "country_lw": 1.2,
        "border_highlight": "#000000",
        "lakes": "#e9e9e9", "rivers": "#c4c4c4", "states_edge": "#bbbbbb",
        "graticule": "#00000018",
        "ring_cmap": ["#111111", "#777777"], "ring_cmap_range": (0.0, 1.0),
        "ring_ls": (0, (4, 3)), "ring_lw": 0.9, "band_alpha": 0.07, "bands_alpha": 0.14,
        "line": "#000000", "line_lw": 1.6, "point": "#000000", "point_edge": "#ffffff",
        "city": "#444444", "city_label": "#222222",
        "label": "#000000", "label_halo": "#ffffff",
        "title": "#000000", "subtitle": "#555555", "credit": "#888888",
        "terrain_land": ["#bdbdbd", "#d6d6d6", "#ececec", "#ffffff"],
        "terrain_sea": ["#7a7a7a", "#a0a0a0", "#bdbdbd"],
        "terrain_overlay": "#000000", "terrain_border": "#000000", "terrain_line": "#000000",
        "terrain_halo": "#ffffffcc",
        "tilted_bg": "#ffffff", "tilted_sea": "#a8a8a8", "tilted_text": "#000000", "tilted_subtext": "#555555",
        "ridge_bg": "#ffffff", "ridge_line": "#000000", "ridge_text": "#000000", "ridge_subtext": "#666666",
    },

    # ---- Forsvaret palette ------------------------------------------------------------
    "forsvaret": {
        **BASE, "label": "Forsvaret",
        "bg": F["lys_gronn"], "ocean": F["lys_bla"], "land": F["lys_beige"],
        "neighbour": F["beige"], "neighbour_edge": F["gronn"], "neighbour_lw": 0.5,
        "country": F["lys_gra"], "country_edge": F["sort"], "country_lw": 1.1,
        "border_highlight": F["koral"],
        "lakes": F["lys_bla"], "rivers": F["sky"], "rivers_lw": 0.4, "states_edge": F["gronn"],
        "graticule": F["sea"] + "33", "graticule_lw": 0.4,
        "ring_cmap": [F["deep_ocean"], F["seagreen"], F["sky"]], "ring_cmap_range": (0.0, 1.0),
        "ring_ls": (0, (5, 3)), "ring_lw": 1.1, "band_alpha": 0.10, "bands_alpha": 0.18,
        "line": F["soil"], "line_lw": 1.8, "point": F["soil"], "point_edge": F["lys_gra"],
        "city": F["sea"], "city_label": F["teal"],
        "label": F["sort"], "label_halo": F["lys_gra"],
        "title": F["sort"], "subtitle": F["sea"], "credit": F["sea"], "title_weight": "bold",
        "legend_bg": F["lys_gra"] + "ee", "legend_text": F["sort"],
        "terrain_land": [F["freshwater"], F["cold_breeze"], F["beige"], F["earth"], F["lys_gra"]],
        "terrain_sea": [F["deep_ocean"], F["sea"], F["light_sky"]],
        "terrain_overlay": F["sort"], "terrain_border": F["gul"], "terrain_line": F["koral"],
        "terrain_halo": F["lys_gra"] + "cc",
        "tilted_bg": F["lys_gronn"], "tilted_sea": F["sky"], "tilted_text": F["sort"], "tilted_subtext": F["sea"],
        "ridge_bg": F["lys_gronn"], "ridge_line": F["sort"], "ridge_sea_alpha": 0.15,
        "ridge_text": F["sort"], "ridge_subtext": F["sea"],
    },
    "forsvaret_natt": {
        **BASE, "label": "Forsvaret natt",
        "bg": F["sort"], "ocean": F["sort"], "land": None,
        "neighbour": F["teal"] + "66", "neighbour_edge": F["seagreen"] + "99", "neighbour_lw": 0.5,
        "country": F["deep_ocean"], "country_edge": F["light_sky"], "country_lw": 1.3,
        "border_highlight": F["gul"],
        "lakes": F["sort"], "rivers": F["teal"], "states_edge": F["seagreen"],
        "graticule": F["lys_gra"] + "12",
        "ring_cmap": [F["gul"], F["koral"], F["lavender"]], "ring_cmap_range": (0.0, 1.0),
        "ring_ls": (0, (4, 3)), "ring_lw": 1.2, "band_alpha": 0.08, "bands_alpha": 0.16,
        "ring_label_bg": F["sort"],
        "glow": True, "glow_passes": ((5.0, 0.07), (2.5, 0.18), (1.0, 1.0)),
        "line": F["gul"], "line_lw": 1.6, "point": F["gul"], "point_edge": F["lys_gra"],
        "city": F["sky"], "city_label": F["lys_bla"],
        "label": F["lys_gra"], "label_halo": F["sort"],
        "title": F["lys_gra"], "subtitle": F["sky"], "credit": F["sea"],
        "legend_bg": F["sort"] + "dd", "legend_text": F["lys_gra"],
        "terrain_land": [F["teal"], F["seagreen"], F["freshwater"], F["beige"], F["lys_gra"]],
        "terrain_sea": [F["sort"], F["deep_ocean"], F["sea"]],
        "terrain_overlay": F["lys_gra"], "terrain_border": F["gul"], "terrain_line": F["koral"],
        "terrain_halo": F["sort"] + "aa",
        "tilted_bg": F["sort"], "tilted_sea": F["deep_ocean"], "tilted_text": F["lys_gra"], "tilted_subtext": F["sky"],
        "ridge_bg": F["sort"], "ridge_line": F["light_sky"], "ridge_sea_alpha": 0.16,
        "ridge_text": F["lys_gra"], "ridge_subtext": F["sky"],
    },
}


def get_theme(name: str) -> dict:
    key = (name or "midnight").lower()
    if key not in THEMES:
        import difflib
        s = difflib.get_close_matches(key, THEMES, n=3)
        raise KeyError(f"Unknown theme {name!r}. Available: {', '.join(THEMES)}"
                       + (f". Did you mean {s[0]}?" if s else ""))
    t = dict(THEMES[key])
    t["name"] = key
    return t


def cmap(spec, name="custom"):
    if isinstance(spec, (list, tuple)):
        return LinearSegmentedColormap.from_list(name, list(spec))
    return matplotlib.colormaps[spec]


def ring_colors(theme: dict, n: int) -> list:
    cm = cmap(theme["ring_cmap"], "rings")
    a, b = theme["ring_cmap_range"]
    if n <= 1:
        return [cm(a)]
    return [cm(a + (b - a) * i / (n - 1)) for i in range(n)]


def hexa(color, alpha=None) -> str:
    """Colour → '#rrggbb' (alpha dropped) for HTML/CSS; use css_rgba for alpha."""
    r, g, b, a = to_rgba(color)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def css_rgba(color, alpha=None) -> str:
    r, g, b, a = to_rgba(color)
    if alpha is not None:
        a = alpha
    return f"rgba({round(r * 255)},{round(g * 255)},{round(b * 255)},{a:.3f})"


def alpha_of(color) -> float:
    return to_rgba(color)[3]


def is_dark(theme: dict) -> bool:
    r, g, b, _ = to_rgba(theme["bg"])
    return 0.299 * r + 0.587 * g + 0.114 * b < 0.5


