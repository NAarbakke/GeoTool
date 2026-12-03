"""GIF animations: rings growing outward from the border, and tilted-3D orbits."""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import patheffects as pe
from matplotlib.animation import PillowWriter

from . import geo
from .render_static import (add_lines, add_poly, draw_arcs, draw_basemap, draw_country, draw_credit,
                            draw_lakes_rivers, draw_points, header, label_points, make_figure, setup_axes,
                            Labeler)
from .scene import _model_to_display, build_scene
from .spec import Spec
from .styles import get_theme, register_fonts, ring_colors


def animate_rings(spec: Spec, output, seconds: float = 3.0, fps: int = 20, dpi: int = 90) -> Path:
    """Grow the outward rings from 0 to the largest radius over ``seconds`` at ``fps``."""
    register_fonts()
    if spec.has_terrain and spec.terrain.get("style") == "tilted3d":
        from .render_terrain import render_tilted3d
        theme = get_theme(spec.theme)
        size = spec.options.get("size_in", [10, 10])
        sc = build_scene(spec, size_in=size)
        return render_tilted3d(sc, theme, [], size, dpi, orbit_gif=output, frames=72)[0]
    if not spec.country or not spec.country.get("rings_out_km"):
        raise ValueError("animate needs [country] with rings_out_km")
    theme = get_theme(spec.theme)
    size = spec.options.get("size_in", [10, 10])
    sc = build_scene(spec, size_in=size)
    model = sc.model
    rings_km = sorted(spec.country["rings_out_km"])
    kmax = rings_km[-1]
    cols = ring_colors(theme, len(rings_km))
    fast = model.ring_poly_m.simplify(2_000)          # light geometry for per-frame buffers

    fig, (ax,) = make_figure(sc, theme, size=size, dpi=dpi)
    setup_axes(ax, sc, theme)
    draw_basemap(ax, sc, theme)
    draw_country(ax, sc, theme)
    draw_lakes_rivers(ax, sc, theme)
    draw_arcs(ax, sc, theme)
    lab = Labeler(ax)
    draw_points(ax, sc, theme, lab)
    label_points(ax, sc, theme, lab)
    draw_credit(ax, sc, theme)
    header(fig, sc, theme)
    counter = ax.text(0.02, 0.97, "", transform=ax.transAxes, color=theme["label"], fontsize=16, weight="bold",
                      va="top", zorder=20, path_effects=[pe.withStroke(linewidth=4, foreground=theme["label_halo"])])

    n = max(2, int(round(seconds * fps)))
    hold = int(fps * 0.8)
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    writer = PillowWriter(fps=fps)
    with writer.saving(fig, str(out), dpi=dpi):
        artists = []
        for k in range(n + hold):
            t = min(1.0, k / (n - 1))
            r_now = kmax * (1 - (1 - t) ** 2)                 # ease-out
            for a in artists:
                a.remove()
            before = set(ax.patches) | set(ax.collections)
            prev_geom = fast
            for i, km in enumerate(rings_km):
                if km > r_now + 1e-9 and i > 0 and rings_km[i - 1] >= r_now:
                    break
                d = min(km, r_now)
                g = fast.buffer(d * 1000, quad_segs=12)
                gd = _model_to_display(model, sc.display, g, sc.lon0)
                band = _model_to_display(model, sc.display, g.difference(prev_geom), sc.lon0)
                add_poly(ax, band, fc=(*cols[i][:3], theme["band_alpha"]), ec="none", zorder=3)
                add_lines(ax, gd.boundary, cols[i], theme["ring_lw"], ls=theme["ring_ls"] if d >= km else "-",
                          zorder=6, glow=theme["glow_passes"] if theme["glow"] else None)
                prev_geom = g
                if d < km:
                    break
            counter.set_text(f"{r_now:,.0f} km")
            artists = [a for a in (set(ax.patches) | set(ax.collections)) - before]
            writer.grab_frame(facecolor=fig.get_facecolor())
    plt.close(fig)
    return out
