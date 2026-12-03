"""Matplotlib renderer → PNG / SVG / PDF."""
from __future__ import annotations

import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import patheffects as pe
from matplotlib.collections import LineCollection
from matplotlib.patches import PathPatch
from matplotlib.path import Path as MPath
from shapely.geometry import LineString, Point

from . import geo
from .scene import Scene, build_scene
from .spec import Spec
from .styles import get_theme, register_fonts, FONT_DISPLAY, is_dark

HEADER_IN = 0.95       # inches reserved above the map for title/subtitle


# ---------------------------------------------------------------- primitives
def poly_path(geom):
    verts, codes = [], []
    for p in geo.iter_polys(geom):
        for ring in [p.exterior, *p.interiors]:
            xy = np.asarray(ring.coords)
            if len(xy) < 3:
                continue
            verts += xy.tolist()
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(xy) - 2) + [MPath.CLOSEPOLY]
    if not verts:
        return None
    return MPath(verts, codes)


def add_poly(ax, geom, **kw):
    path = poly_path(geom)
    if path is not None:
        ax.add_patch(PathPatch(path, **kw))


def line_segments(geom) -> list:
    return [np.asarray(l.coords) for l in geo.iter_lines(geom) if len(l.coords) > 1]


def add_lines(ax, geom_or_list, color, lw, ls="-", alpha=1.0, zorder=3, glow=None, capstyle="round"):
    segs = geom_or_list if isinstance(geom_or_list, list) else line_segments(geom_or_list)
    if not segs:
        return
    passes = glow if glow else ((1.0, 1.0),)
    rgba = matplotlib.colors.to_rgba(color)
    for wmul, a in passes:
        c = (*rgba[:3], rgba[3] * alpha * a)
        lc = LineCollection(segs, colors=[c], linewidths=lw * wmul, linestyles=ls if wmul == 1.0 else "-",
                            zorder=zorder, capstyle=capstyle, joinstyle="round")
        ax.add_collection(lc)


def halo(theme, width=3.0):
    return [pe.withStroke(linewidth=width, foreground=theme["label_halo"])]


# ---------------------------------------------------------------- label placement
class Labeler:
    """Greedy collision avoidance for text, in display (pixel) space."""

    def __init__(self, ax, pad_px=3):
        self.ax = ax
        self.fig = ax.figure
        self.renderer = self.fig.canvas.get_renderer()
        self.boxes = []
        self.pad = pad_px
        self.axbox = ax.get_window_extent(self.renderer)

    def _bbox(self, t):
        bb = t.get_window_extent(self.renderer)
        return bb.expanded(1, 1).padded(self.pad)

    def fits(self, bb, inside=True):
        if inside and not (self.axbox.x0 + 2 <= bb.x0 and bb.x1 <= self.axbox.x1 - 2
                           and self.axbox.y0 + 2 <= bb.y0 and bb.y1 <= self.axbox.y1 - 2):
            return False
        return not any(bb.overlaps(b) for b in self.boxes)

    def reserve_point(self, x, y, r_px=5):
        px, py = self.ax.transData.transform((x, y))
        from matplotlib.transforms import Bbox
        self.boxes.append(Bbox([[px - r_px, py - r_px], [px + r_px, py + r_px]]))

    def reserve_text(self, t):
        self.boxes.append(self._bbox(t))

    def place(self, candidates, text, force=False, **kw):
        """Try (x, y, ha, va) candidates; keep the first that fits. Returns the Text or None."""
        last = None
        for x, y, ha, va in candidates:
            t = self.ax.text(x, y, text, ha=ha, va=va, **kw)
            bb = self._bbox(t)
            if self.fits(bb):
                self.boxes.append(bb)
                return t
            t.remove()
            last = (x, y, ha, va)
        if force and last is not None:
            x, y, ha, va = candidates[0]
            t = self.ax.text(x, y, text, ha=ha, va=va, **kw)
            self.boxes.append(self._bbox(t))
            return t
        return None


def point_candidates(x, y, off):
    """Positions around a point marker: right, left, above, below, diagonals."""
    return [(x + off, y, "left", "center"), (x - off, y, "right", "center"),
            (x, y + off, "center", "bottom"), (x, y - off, "center", "top"),
            (x + off * .7, y + off * .7, "left", "bottom"), (x - off * .7, y + off * .7, "right", "bottom"),
            (x + off * .7, y - off * .7, "left", "top"), (x - off * .7, y - off * .7, "right", "top")]


# ---------------------------------------------------------------- layout
def make_figure(sc: Scene, theme, size=None, dpi=None, ncols=1, header=True):
    size = size or sc.spec.options.get("size_in", [10, 10])
    dpi = dpi or sc.spec.options.get("dpi", 200)
    fw, fh = size[0] * ncols, size[1]
    fig = plt.figure(figsize=(fw, fh), dpi=dpi)
    fig.patch.set_facecolor(theme["bg"])
    axes = []
    pad = 0.25 / fw
    head = (HEADER_IN if header else 0.25) / fh
    for i in range(ncols):
        x0 = i / ncols + pad
        ax = fig.add_axes([x0, 0.25 / fh, 1 / ncols - 2 * pad, 1 - head - 0.25 / fh])
        axes.append(ax)
    return fig, axes


def setup_axes(ax, sc: Scene, theme):
    ax.set_facecolor(theme["ocean"])
    x0, y0, x1, y1 = sc.view
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
    ax.set_aspect("equal", adjustable="datalim" if False else "box")
    ax.set_xticks([]); ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    if sc.display.kind == "orthographic":
        ax.set_facecolor(theme["bg"])
        disk = Point(0, 0).buffer(geo.R_EARTH, quad_segs=128)
        add_poly(ax, disk, fc=theme["ocean"], ec=theme["neighbour_edge"], lw=0.8, zorder=0)
    elif sc.display.kind == "robinson":
        ax.set_facecolor(theme["bg"])
        lons = np.r_[np.full(181, -179.999), np.full(181, 179.999)] + sc.display.lon0
        lats = np.r_[np.linspace(-90, 90, 181), np.linspace(90, -90, 181)]
        x, y = sc.display.fwd(lons, lats)
        from shapely.geometry import Polygon
        add_poly(ax, Polygon(np.c_[x, y]), fc=theme["ocean"], ec=theme["neighbour_edge"], lw=0.8, zorder=0)


def header(fig, sc: Scene, theme, x=None, title=None, subtitle=None, width_frac=1.0):
    fw, fh = fig.get_size_inches()
    left = (x if x is not None else 0) + 0.3 / fw
    title = sc.spec.title if title is None else title
    subtitle = sc.spec.subtitle if subtitle is None else subtitle
    if title:
        fig.text(left, 1 - 0.42 / fh, title, color=theme["title"], fontsize=21, family=FONT_DISPLAY,
                 weight=theme["title_weight"], va="baseline", ha="left")
    if subtitle:
        fig.text(left, 1 - 0.72 / fh, subtitle, color=theme["subtitle"], fontsize=10.5, va="baseline", ha="left")


# ---------------------------------------------------------------- layers
def draw_basemap(ax, sc: Scene, theme):
    L = sc.layers
    if "land" in L and theme.get("land"):
        for _, g in L["land"]:
            add_poly(ax, g, fc=theme["land"], ec="none", zorder=1)
    for _, g in L.get("graticule", []):
        add_lines(ax, g, theme["graticule"], theme["graticule_lw"], zorder=1.5)
    for _, g in L.get("countries", []):
        add_poly(ax, g, fc=theme["neighbour"], ec=theme["neighbour_edge"], lw=theme["neighbour_lw"], zorder=2)


def draw_lakes_rivers(ax, sc, theme, z=4.6):
    if theme.get("lakes"):
        for _, g in sc.layers.get("lakes", []):
            add_poly(ax, g, fc=theme["lakes"], ec="none", zorder=z)
    if theme.get("rivers"):
        for _, g in sc.layers.get("rivers", []):
            add_lines(ax, g, theme["rivers"], theme["rivers_lw"], zorder=z)
    for _, g in sc.layers.get("states", []):
        add_lines(ax, g.boundary, theme["states_edge"], 0.4, zorder=z + 0.1)


def draw_rings(ax, sc: Scene, theme, style=None, terrain=False):
    style = style or (sc.spec.country or {}).get("ring_style", "gradient")
    glow = theme["glow_passes"] if theme["glow"] and not terrain else None
    for r in sorted(sc.rings, key=lambda r: (r.direction != "out", -r.km)):
        col = r.color
        if terrain:
            col = matplotlib.colors.to_rgba(theme["terrain_overlay"])
        if style in ("gradient", "bands") and not terrain and r.band is not None:
            a = theme["band_alpha"] if style == "gradient" else theme["bands_alpha"]
            z = 3 if r.direction == "out" else 5.2
            add_poly(ax, r.band, fc=(*col[:3], a), ec="none", zorder=z)
        ls = theme["ring_ls"] if r.direction == "out" else theme["ring_in_ls"]
        if style == "bands":
            ls = "-"
        lw = theme["ring_lw"] * (0.8 if style == "bands" else 1.0)
        add_lines(ax, r.outline, col, lw, ls=ls, zorder=6, glow=glow, alpha=0.95)


def draw_country(ax, sc: Scene, theme, terrain=False):
    if sc.country_xy is None:
        return
    if not terrain:
        add_poly(ax, sc.country_xy, fc=theme["country"], ec="none", zorder=4.5)
    edge = theme["terrain_border"] if terrain else theme["country_edge"]
    full_edge_alpha = 1.0 if sc.border_xy is None else 0.45
    glow = theme["glow_passes"] if theme["glow"] and not terrain else None
    add_lines(ax, sc.country_xy.boundary, edge, theme["country_lw"], zorder=7, glow=glow, alpha=full_edge_alpha)
    if sc.border_xy is not None and not sc.border_xy.is_empty:
        add_lines(ax, sc.border_xy, theme["border_highlight"] if not terrain else theme["terrain_border"],
                  theme["country_lw"] * 1.8, zorder=7.2, glow=glow)


def draw_arcs(ax, sc: Scene, theme, terrain=False):
    col = theme["terrain_line"] if terrain else theme["line"]
    glow = theme["glow_passes"] if theme["glow"] else None
    for a in sc.arcs:
        segs = [s[np.isfinite(s).all(1)] for s in a.parts_xy]
        segs = [s for s in segs if len(s) > 1]
        if terrain and not glow:
            for s in segs:
                ax.plot(s[:, 0], s[:, 1], color=col, lw=theme["line_lw"] * 1.2, zorder=8, solid_capstyle="round",
                        path_effects=[pe.withStroke(linewidth=theme["line_lw"] * 3, foreground=theme["terrain_halo"])])
        else:
            add_lines(ax, segs, col, theme["line_lw"], zorder=8, glow=glow)


def draw_points(ax, sc: Scene, theme, lab: Labeler, terrain=False):
    col = theme["terrain_line"] if terrain else theme["point"]
    for p in sc.points:
        if not np.isfinite(p.xy).all():
            continue
        ax.scatter([p.xy[0]], [p.xy[1]], s=34, color=col, edgecolor=theme["point_edge"], lw=0.8, zorder=10)
        lab.reserve_point(*p.xy, r_px=6)


def label_points(ax, sc: Scene, theme, lab: Labeler, terrain=False):
    off = (sc.view[2] - sc.view[0]) * 0.008
    color = theme["label"]
    hcol = theme["terrain_halo"] if terrain else theme["label_halo"]
    for p in sc.points:
        if not p.label or not np.isfinite(p.xy).all():
            continue
        lab.place(point_candidates(p.xy[0], p.xy[1], off), p.name, force=True, color=color, fontsize=10,
                  weight="semibold", zorder=12, path_effects=[pe.withStroke(linewidth=3, foreground=hcol)])


def label_arcs(ax, sc: Scene, theme, lab: Labeler, terrain=False):
    hcol = theme["terrain_halo"] if terrain else theme["label_halo"]
    for a in sc.arcs:
        if not a.label:
            continue
        segs = [s[np.isfinite(s).all(1)] for s in a.parts_xy]
        s = max(segs, key=len)
        if len(s) < 2:
            continue
        cands = []
        n = len(s)
        off = (sc.view[2] - sc.view[0]) * 0.01
        for frac in (0.5, 0.4, 0.6, 0.3, 0.7, 0.25, 0.75):
            i = min(n - 2, max(0, int(frac * (n - 1))))
            (x, y), (x2, y2) = s[i], s[i + 1]
            dx, dy = x2 - x, y2 - y
            L = math.hypot(dx, dy) or 1
            nx, ny = -dy / L, dx / L         # normal
            for sgn in (1, -1):
                ha = "left" if nx * sgn > 0.2 else "right" if nx * sgn < -0.2 else "center"
                va = "bottom" if ny * sgn > 0.2 else "top" if ny * sgn < -0.2 else "center"
                cands.append((x + sgn * nx * off, y + sgn * ny * off, ha, va))
        lab.place(cands, a.label, force=True, color=theme["label"], fontsize=11, weight="bold", zorder=12,
                  path_effects=[pe.withStroke(linewidth=3.5, foreground=hcol)])


def ring_label_text(r) -> str:
    if r.direction == "out":
        return f"{r.km:,.0f} km"
    return f"{r.km:,.0f} km in · {r.pct_remaining:.0f}%"


def label_rings(ax, sc: Scene, theme, lab: Labeler, terrain=False, rings=None):
    if not sc.rings and rings is None:
        return
    rings = sc.rings if rings is None else rings
    bearing0 = float(sc.spec.options.get("ring_label_bearing", 225))
    cx, cy = sc.center_xy
    R = 4 * max(sc.view[2] - sc.view[0], sc.view[3] - sc.view[1])
    deltas = [0]
    for k in range(1, 16):
        deltas += [12 * k, -12 * k]
    for r in sorted(rings, key=lambda r: (r.direction, r.km)):
        if r.outline is None or r.outline.is_empty:
            continue
        cands = []
        for d in deltas:
            b = math.radians(bearing0 + d)
            ray = LineString([(cx, cy), (cx + R * math.sin(b), cy + R * math.cos(b))])
            hit = ray.intersection(r.outline)
            pts = [g for g in getattr(hit, "geoms", [hit]) if g.geom_type == "Point" and not g.is_empty]
            if not pts:
                continue
            p = max(pts, key=lambda q: (q.x - cx) ** 2 + (q.y - cy) ** 2) if r.direction == "out" \
                else min(pts, key=lambda q: (q.x - cx) ** 2 + (q.y - cy) ** 2)
            cands.append((p.x, p.y, "center", "center"))
        col = r.color if not terrain else matplotlib.colors.to_rgba(theme["terrain_overlay"])
        hcol = theme["terrain_halo"] if terrain else (theme["ring_label_bg"] or theme["label_halo"])
        kw = dict(color=col if not terrain else theme["terrain_overlay"], fontsize=8.5, weight="semibold", zorder=11)
        if theme.get("ring_label_bg") and not terrain:
            kw["bbox"] = dict(fc=hcol, ec="none", pad=1.2, alpha=0.92)
        else:
            kw["path_effects"] = [pe.withStroke(linewidth=3, foreground=hcol)]
        # keep the label colour readable on its background
        if not terrain and is_dark(theme) and sum(col[:3]) / 3 < 0.25:
            kw["color"] = tuple(min(1, c + 0.35) for c in col[:3])
        lab.place(cands, ring_label_text(r), **kw)


def label_cities(ax, sc: Scene, theme, lab: Labeler, terrain=False, max_labels=40):
    off = (sc.view[2] - sc.view[0]) * 0.006
    hcol = theme["terrain_halo"] if terrain else theme["label_halo"]
    n = 0
    for c, (x, y) in sc.cities:
        if n >= max_labels:
            break
        t = lab.place(point_candidates(x, y, off)[:4], c.name, color=theme["city_label"] if not terrain else theme["terrain_overlay"],
                      fontsize=7.5, zorder=9.5, path_effects=[pe.withStroke(linewidth=2.5, foreground=hcol)])
        if t is not None:
            ax.scatter([x], [y], s=7, color=theme["city"] if not terrain else theme["terrain_overlay"], lw=0, zorder=9.4)
            n += 1


# ---------------------------------------------------------------- furniture
def nice_number(x):
    e = 10 ** math.floor(math.log10(x))
    for m in (1, 2, 2.5, 5, 10):
        if m * e >= x:
            return m * e
    return 10 * e


def draw_scale_bar(ax, sc: Scene, theme, lab: Labeler, terrain=False):
    if sc.display.kind in ("robinson", "orthographic", "mercator") and sc.width_km > 8000:
        return            # scale varies too much across the map to be honest
    x0, y0, x1, y1 = sc.view
    w, h = x1 - x0, y1 - y0
    bx, by = x0 + 0.04 * w, y0 + 0.045 * h
    # metres per display unit at the bar location, measured geodesically
    probe = 0.01 * w
    lo, la = sc.display.inv(np.array([bx, bx + probe]), np.array([by, by]))
    if not np.isfinite(lo).all():
        return
    m_per_unit = geo.GEOD.inv(lo[0], la[0], lo[1], la[1])[2] / probe
    target_km = 0.2 * w * m_per_unit / 1000
    km = nice_number(target_km * 0.7)
    L = km * 1000 / m_per_unit
    col = theme["terrain_overlay"] if terrain else theme["label"]
    hcol = theme["terrain_halo"] if terrain else theme["label_halo"]
    eff = [pe.withStroke(linewidth=3, foreground=hcol)]
    ax.plot([bx, bx + L], [by, by], color=col, lw=2.2, solid_capstyle="butt", zorder=13, path_effects=eff)
    for xx in (bx, bx + L / 2, bx + L):
        ax.plot([xx, xx], [by, by + 0.006 * h], color=col, lw=1, zorder=13)
    label = f"{km:,.0f} km" if km >= 1 else f"{km * 1000:,.0f} m"
    t = ax.text(bx + L / 2, by + 0.011 * h, label, ha="center", va="bottom", color=col, fontsize=8.5,
                weight="medium", zorder=13, path_effects=eff)
    lab.reserve_text(t)
    from matplotlib.transforms import Bbox
    p0 = ax.transData.transform((bx, by)); p1 = ax.transData.transform((bx + L, by))
    lab.boxes.append(Bbox([[p0[0] - 4, p0[1] - 6], [p1[0] + 4, p1[1] + 8]]))


def draw_north_arrow(ax, sc: Scene, theme, lab: Labeler, terrain=False):
    x0, y0, x1, y1 = sc.view
    w, h = x1 - x0, y1 - y0
    x, y = x1 - 0.05 * w, y1 - 0.1 * h
    lo, la = sc.display.inv(np.array([x]), np.array([y]))
    xn, yn = sc.display.fwd(lo, np.minimum(la + 0.5, 89.9))
    ang = math.atan2(float(xn[0]) - x, float(yn[0]) - y)
    L = 0.045 * h
    col = theme["terrain_overlay"] if terrain else theme["label"]
    ax.annotate("", xy=(x + L * math.sin(ang), y + L * math.cos(ang)), xytext=(x, y),
                arrowprops=dict(arrowstyle="-|>", color=col, lw=1.4), zorder=13)
    t = ax.text(x + 1.25 * L * math.sin(ang), y + 1.25 * L * math.cos(ang), "N", ha="center", va="bottom",
                color=col, fontsize=10, weight="bold", zorder=13)
    lab.reserve_text(t)


def draw_credit(ax, sc: Scene, theme, terrain=False, extra=()):
    txt = " · ".join([*sc.credits, *extra])
    col = theme["terrain_overlay"] if terrain else theme["credit"]
    hcol = theme["terrain_halo"] if terrain else theme["label_halo"]
    ax.text(0.99, 0.012, txt, transform=ax.transAxes, ha="right", va="bottom", fontsize=6.5, color=col,
            zorder=14, alpha=0.9 if not terrain else 0.85, path_effects=[pe.withStroke(linewidth=2, foreground=hcol)])


def draw_legend(ax, sc: Scene, theme, terrain=False):
    """Small key for the arcs (distance list), top-right inside the map."""
    if not sc.arcs or not sc.spec.options.get("legend", True) or len(sc.arcs) < 2:
        return
    lines = [f"{a.a.name} → {a.b.name}: {a.m.km:,.0f} km" for a in sc.arcs]
    chained = all(p.b is q.a for p, q in zip(sc.arcs[:-1], sc.arcs[1:]))
    if chained:                      # a route: the total means something; for a hub it doesn't
        lines.append(f"Total: {sum(a.m.km for a in sc.arcs):,.0f} km")
    ax.text(0.985, 0.985, "\n".join(lines), transform=ax.transAxes, ha="right", va="top", fontsize=8.5,
            color=theme["legend_text"], zorder=14, linespacing=1.5,
            bbox=dict(boxstyle="round,pad=0.6", fc=theme["legend_bg"], ec=theme["neighbour_edge"], lw=0.5))


# ---------------------------------------------------------------- whole map
def draw_map(ax, sc: Scene, theme, base="vector"):
    """Draw one scene into an axes. ``base``: vector | hillshade."""
    setup_axes(ax, sc, theme)
    terrain = base == "hillshade"
    if terrain:
        from .render_terrain import draw_hillshade
        draw_hillshade(ax, sc, theme)
        sc.credits = [*sc.credits, "Elevation: NOAA ETOPO"] if "Elevation: NOAA ETOPO" not in sc.credits else sc.credits
        for _, g in sc.layers.get("countries", []):
            add_lines(ax, g.boundary, theme["terrain_overlay"], 0.4, alpha=0.45, zorder=2)
    else:
        draw_basemap(ax, sc, theme)
    draw_rings(ax, sc, theme, terrain=terrain)
    if not terrain:
        draw_country(ax, sc, theme)
        draw_lakes_rivers(ax, sc, theme)
    else:
        draw_country(ax, sc, theme, terrain=True)
    draw_arcs(ax, sc, theme, terrain=terrain)
    lab = Labeler(ax)
    draw_points(ax, sc, theme, lab, terrain=terrain)
    opts = sc.spec.options
    if opts.get("scale_bar", True):
        draw_scale_bar(ax, sc, theme, lab, terrain=terrain)
    if opts.get("north_arrow", False):
        draw_north_arrow(ax, sc, theme, lab, terrain=terrain)
    draw_legend(ax, sc, theme, terrain=terrain)
    if sc.arcs and len(sc.arcs) >= 2 and opts.get("legend", True):
        from matplotlib.transforms import Bbox
        fig = ax.figure
        lab.boxes.append(Bbox.from_extents(lab.axbox.x1 - 0.36 * lab.axbox.width, lab.axbox.y1 - 0.06 * lab.axbox.height * (len(sc.arcs) + 1),
                                           lab.axbox.x1, lab.axbox.y1))
    label_arcs(ax, sc, theme, lab, terrain=terrain)
    label_points(ax, sc, theme, lab, terrain=terrain)
    label_rings(ax, sc, theme, lab, terrain=terrain)
    label_cities(ax, sc, theme, lab, terrain=terrain)
    if opts.get("credit", True):
        draw_credit(ax, sc, theme, terrain=terrain)
    return lab


def render(spec: Spec, outputs: list[str] | None = None) -> list[Path]:
    """Render the spec to static files (PNG/SVG/PDF). Terrain specs dispatch to render_terrain."""
    register_fonts()
    outputs = [o for o in (outputs or spec.output) if Path(o).suffix.lower() in (".png", ".svg", ".pdf", ".jpg")]
    if not outputs:
        return []
    if spec.has_terrain and spec.terrain.get("style") != "hillshade":
        from .render_terrain import render_terrain
        return render_terrain(spec, outputs)
    theme = get_theme(spec.theme)
    panels = spec.panel_specs()
    size = spec.options.get("size_in", [10, 10])
    scenes = [build_scene(p, size_in=size) for p in panels]
    multi = len(scenes) > 1
    fig, axes = make_figure(scenes[0], theme, size=size, ncols=len(scenes), header=True)
    if multi:
        # shared title across the figure, panel titles as subtitles
        header(fig, scenes[0], theme, title=spec.title, subtitle=spec.subtitle)
    for i, (ax, sc) in enumerate(zip(axes, scenes)):
        draw_map(ax, sc, theme, base="hillshade" if spec.has_terrain else "vector")
        if multi:
            ax.text(0.02, 0.985, panels[i].title, transform=ax.transAxes, ha="left", va="top", fontsize=12,
                    weight="semibold", color=theme["title"], zorder=15,
                    path_effects=[pe.withStroke(linewidth=3, foreground=theme["label_halo"])])
    if not multi:
        header(fig, scenes[0], theme)
    written = []
    for o in outputs:
        o = Path(o)
        o.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(o, facecolor=fig.get_facecolor(), dpi=spec.options.get("dpi", 200))
        written.append(o)
    plt.close(fig)
    return written
