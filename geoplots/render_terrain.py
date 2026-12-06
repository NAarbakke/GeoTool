"""Terrain renderers: hillshade basemap, ridgeline, tilted 3D (matplotlib) and optional PyVista."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import patheffects as pe
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.colors import LightSource, to_rgba

from . import geo, terrain
from .scene import Scene, build_scene
from .spec import Spec
from .styles import FONT_DISPLAY, cmap, get_theme, register_fonts

CREDIT = "Elevation: NOAA ETOPO"


def _opts(sc: Scene) -> dict:
    return dict(sc.spec.terrain or {})


def _dem(sc: Scene):
    return terrain.load_dem(_opts(sc).get("source") or sc.spec.options.get("elevation") or None)


def _credits(sc: Scene):
    if CREDIT not in sc.credits:
        sc.credits = [*sc.credits, CREDIT]


def overlay_lines(sc: Scene):
    """All vector overlays as lists of display-coord arrays: (kind, ring|None, [xy arrays])."""
    out = []
    for r in sc.rings:
        out.append(("ring", r, [np.asarray(l.coords) for l in geo.iter_lines(r.outline)]))
    if sc.country_xy is not None:
        geom = sc.border_xy if sc.border_xy is not None and not sc.border_xy.is_empty else sc.country_xy.boundary
        out.append(("border", None, [np.asarray(l.coords) for l in geo.iter_lines(geom)]))
    for a in sc.arcs:
        out.append(("arc", a, [s[np.isfinite(s).all(1)] for s in a.parts_xy]))
    return out


def z_along(sc: Scene, dem, xy: np.ndarray) -> np.ndarray:
    lon, lat = sc.display.inv(xy[:, 0], xy[:, 1])
    return dem.sample(lon, lat)


def densify_xy(xy: np.ndarray, step: float) -> np.ndarray:
    if len(xy) < 2:
        return xy
    d = np.hypot(*np.diff(xy, axis=0).T)
    n = np.maximum(1, np.ceil(d / step).astype(int))
    pts = [xy[0:1]]
    for p, q, k in zip(xy[:-1], xy[1:], n):
        t = np.arange(1, k + 1)[:, None] / k
        pts.append(p + (q - p) * t)
    return np.concatenate(pts)


# ---------------------------------------------------------------- hillshade
def draw_hillshade(ax, sc: Scene, theme):
    """Shaded-relief basemap for the static renderer (rings/borders/points are drawn on top)."""
    o = _opts(sc)
    dem = _dem(sc)
    fig = ax.figure
    bb = ax.get_window_extent()
    x0, y0, x1, y1 = sc.view
    res = terrain.choose_resolution(x1 - x0, y1 - y0, bb.width, dem)
    xs, ys, z = terrain.grid(sc.display, sc.view, res, dem)
    rgb = terrain.shade(z, theme, res, azimuth=o.get("azimuth", 315), altitude=o.get("altitude", 40),
                        vert_exag=o.get("vert_exag"), blend=o.get("blend", "soft"))
    ax.imshow(rgb, origin="lower", extent=(x0, x0 + res * len(xs), y0, y0 + res * len(ys)),
              interpolation="bilinear", zorder=0.5)
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
    _credits(sc)


# ---------------------------------------------------------------- ridgeline
def render_ridgeline(sc: Scene, theme, outputs, size, dpi):
    o = _opts(sc)
    dem = _dem(sc)
    x0, y0, x1, y1 = sc.view
    W, H = x1 - x0, y1 - y0
    n_lines = int(o.get("line_count", 120))
    row_step = H / n_lines
    col_res = max(dem.res_m / 2, W / 900)
    xs = np.arange(x0, x1 + col_res, col_res)
    ys = y0 + row_step * (np.arange(n_lines) + 0.5)
    X, Y = np.meshgrid(xs, ys)
    lon, lat = sc.display.inv(X, Y)
    z = dem.sample(lon, lat)
    z = np.where(np.isfinite(z), z, 0)
    zl = np.clip(z, 0, None)
    zmax = max(500.0, float(np.percentile(zl[zl > 0], 99.5)) if (zl > 0).any() else 500.0)
    scale = float(o.get("height_scale", 1.0)) * 0.07 * H / zmax        # display metres per metre

    bg = o.get("background", theme["ridge_bg"])
    line_col = to_rgba(o.get("color", theme["ridge_line"]))
    sea_mode = o.get("sea", "faint")
    sea_alpha = {"faint": theme["ridge_sea_alpha"], "hidden": 0.0, "same": 1.0}.get(sea_mode, theme["ridge_sea_alpha"])
    lw = float(o.get("line_width", 0.8))
    grad = bool(o.get("fill_gradient", False))

    fig = plt.figure(figsize=size, dpi=dpi)
    fig.patch.set_facecolor(bg)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_facecolor(bg)
    top = ys[-1] + zmax * scale * 1.05
    title_space = 0.11 * H
    ax.set_xlim(x0, x1); ax.set_ylim(y0 - title_space, top)
    ax.axis("off")
    fill_cmap = cmap(theme["terrain_land"], "ridgefill")
    for i in range(n_lines - 1, -1, -1):                  # far (north, top) first
        zo = (n_lines - i)
        yl = ys[i] + zl[i] * scale
        ax.fill_between(xs, ys[i] - 2 * row_step, yl, color=bg, lw=0, zorder=zo)
        if grad:
            v = np.clip(zl[i] / zmax, 0, 1)
            quads = [((xs[j], ys[i]), (xs[j], yl[j]), (xs[j + 1], yl[j + 1]), (xs[j + 1], ys[i]))
                     for j in range(len(xs) - 1) if v[j] > 0.02]
            cols = [(*fill_cmap(v[j])[:3], 0.35) for j in range(len(xs) - 1) if v[j] > 0.02]
            if quads:
                ax.add_collection(PolyCollection(quads, facecolors=cols, lw=0, zorder=zo + 0.2))
        seg = np.stack([np.c_[xs[:-1], yl[:-1]], np.c_[xs[1:], yl[1:]]], axis=1)
        land = (z[i][:-1] > 0) | (z[i][1:] > 0)
        cols = np.where(land[:, None], [line_col[:3] + (1.0,)], [line_col[:3] + (sea_alpha,)])
        ax.add_collection(LineCollection(seg, colors=cols, linewidths=lw, zorder=zo + 0.5))

    # draped overlays: offset by the same elevation as the ridges
    ztop = n_lines + 10
    halo = [pe.withStroke(linewidth=3, foreground=bg)]
    for kind, obj, parts in overlay_lines(sc):
        if kind == "border" and not o.get("draw_border", True):
            continue
        col = theme["terrain_border"] if kind == "border" else theme["terrain_line"] if kind == "arc" else (
            obj.color if obj is not None else theme["terrain_overlay"])
        for xy in parts:
            if len(xy) < 2:
                continue
            if xy[:, 0].max() < x0 or xy[:, 0].min() > x1 or xy[:, 1].max() < y0 or xy[:, 1].min() > y1:
                continue                     # outside the view (e.g. a distant island of the country)
            xy = densify_xy(xy, col_res)
            zz = np.clip(np.nan_to_num(z_along(sc, dem, xy)), 0, None)
            ax.plot(xy[:, 0], xy[:, 1] + zz * scale, color=col, lw=1.3 if kind != "ring" else 1.0,
                    ls="-" if kind != "ring" else (0, (4, 2)), zorder=ztop, path_effects=halo)
    from .render_static import Labeler, point_candidates, ring_label_text
    lab = Labeler(ax)
    off = W * 0.008
    for p in sc.points:
        zz = max(0.0, float(np.nan_to_num(dem.sample(p.lon, p.lat))))
        x, y = p.xy[0], p.xy[1] + zz * scale
        ax.scatter([x], [y], s=26, color=theme["terrain_line"], edgecolor=bg, lw=0.8, zorder=ztop + 1)
        lab.reserve_point(x, y)
        if p.label:
            lab.place(point_candidates(x, y, off), p.name, force=True, color=theme["ridge_text"], fontsize=9.5,
                      weight="semibold", zorder=ztop + 2, path_effects=halo)
    for a in sc.arcs:
        if a.label:
            s = max(a.parts_xy, key=len); m = s[len(s) // 2]
            zz = max(0.0, float(np.nan_to_num(z_along(sc, dem, m[None])[0])))
            lab.place(point_candidates(m[0], m[1] + zz * scale, off), a.label, force=True, color=theme["ridge_text"],
                      fontsize=10, weight="bold", zorder=ztop + 2, path_effects=halo)
    title = sc.spec.title or ""
    ax.text(0.5, 0.045, title.upper() if o.get("uppercase_title", True) else title, transform=ax.transAxes,
            color=theme["ridge_text"], ha="center", fontsize=22, family=FONT_DISPLAY, weight="bold", zorder=1e5,
            path_effects=[pe.withStroke(linewidth=6, foreground=bg)])
    sub = sc.spec.subtitle or f"ridgeline elevation · {dem.name.split('_')[1].upper()}"
    ax.text(0.5, 0.018, sub, transform=ax.transAxes, color=theme["ridge_subtext"], ha="center", fontsize=9,
            zorder=1e5, path_effects=[pe.withStroke(linewidth=4, foreground=bg)])
    _credits(sc)
    ax.text(0.99, 0.006, " · ".join(sc.credits), transform=ax.transAxes, ha="right", va="bottom", fontsize=6,
            color=theme["ridge_subtext"], zorder=1e5, alpha=0.8)
    return _save(fig, outputs, bg)


# ---------------------------------------------------------------- tilted 3D
def _tilted_setup(sc: Scene, theme, size, dpi, max_cells=300):
    o = _opts(sc)
    dem = _dem(sc)
    x0, y0, x1, y1 = sc.view
    res = terrain.choose_resolution(x1 - x0, y1 - y0, size[0] * dpi, dem, max_cells=max_cells)
    min_cells = int(o.get("min_cells", 160))
    if max(x1 - x0, y1 - y0) / res < min_cells:
        # Few source cells across the view: sample bilinearly at a finer spacing so the surface is
        # smooth instead of blocky. This interpolates; it adds no detail the source doesn't have.
        res = max(x1 - x0, y1 - y0) / min_cells
        _hint_sharper(dem, sc)
    xs, ys, z = terrain.grid(sc.display, sc.view, res, dem)
    z = np.where(np.isfinite(z), z, 0)
    zc = np.clip(z, 0, None)
    exag = float(o.get("exaggeration", 0) or auto_exaggeration(xs, ys, zc))
    land = cmap(theme["terrain_land"], "tland")
    ls = LightSource(azdeg=o.get("azimuth", 300), altdeg=o.get("altitude", 35))
    vmax = max(1000.0, float(np.percentile(zc[zc > 0], 99.5)) if (zc > 0).any() else 1000.0)
    rgb = ls.shade(zc, cmap=land, vert_exag=terrain.auto_vert_exag(res), dx=res, dy=res, blend_mode="soft",
                   vmin=0, vmax=vmax)
    rgb[z <= 0] = to_rgba(theme["tilted_sea"])        # flat sea so lowland plains read as land
    return dem, res, xs, ys, z, zc, rgb, exag


_hinted = set()


def _hint_sharper(dem, sc):
    if "etopo1" in dem.name and dem.name not in _hinted:
        _hinted.add(dem.name)
        print(f"note: {dem.name} has ~{dem.res_m / 1000:.0f} km cells, coarse for a {sc.width_km:,.0f} km view. "
              "For sharper terrain run scripts/fetch_elevation.py once while online.", file=sys.stderr)


def auto_exaggeration(xs, ys, zc) -> float:
    """Exaggeration that makes the relief ~8% of the map width (true metric scale × factor)."""
    span = max(np.ptp(xs), np.ptp(ys))
    zr = max(float(np.percentile(zc, 99.5)), 300.0)
    return float(np.clip(0.08 * span / zr, 1.0, 200.0))


def render_tilted3d(sc: Scene, theme, outputs, size, dpi, orbit_gif=None, frames=72):
    o = _opts(sc)
    dem, res, xs, ys, z, zc, rgb, exag = _tilted_setup(sc, theme, size, dpi)
    X, Y = np.meshgrid(xs, ys)
    bg = theme["tilted_bg"]
    fig = plt.figure(figsize=size, dpi=dpi)
    fig.patch.set_facecolor(bg)
    fig.subplots_adjust(0, 0, 1, 1)
    ax = fig.add_subplot(projection="3d", computed_zorder=False)
    ax.set_facecolor(bg)
    Z = zc * exag
    ax.plot_surface(X, Y, Z, facecolors=rgb, rstride=1, cstride=1, linewidth=0, antialiased=False, shade=False)
    lift = max(np.ptp(Z) * 0.02, 1.0)
    for kind, obj, parts in overlay_lines(sc):
        col = theme["terrain_border"] if kind == "border" else theme["terrain_line"] if kind == "arc" else "#ff9f1c" \
            if theme["name"] == "midnight" else theme["terrain_overlay"]
        for xy in parts:
            if len(xy) < 2:
                continue
            xy = densify_xy(xy, res)
            inside = (xy[:, 0] >= xs[0]) & (xy[:, 0] <= xs[-1]) & (xy[:, 1] >= ys[0]) & (xy[:, 1] <= ys[-1])
            zz = np.clip(np.nan_to_num(z_along(sc, dem, xy)), 0, None) * exag + lift
            xyz = np.c_[xy, zz]
            xyz[~inside] = np.nan
            ax.plot(xyz[:, 0], xyz[:, 1], xyz[:, 2], color=col, lw=1.3 if kind == "border" else 1.0, zorder=5)
    for p in sc.points:
        zz = max(0.0, float(np.nan_to_num(dem.sample(p.lon, p.lat)))) * exag + lift * 2
        ax.scatter([p.xy[0]], [p.xy[1]], [zz], s=22, color=theme["terrain_line"], edgecolor="white", lw=0.6,
                   zorder=6, depthshade=False)
        if p.label:
            ax.text(p.xy[0], p.xy[1], zz + lift * 3, p.name, color=theme["tilted_text"], fontsize=9, weight="semibold",
                    zorder=7, path_effects=[pe.withStroke(linewidth=3, foreground=bg)])
    ax.view_init(elev=o.get("view_elev", 42), azim=o.get("view_azim", -90))
    zr = max(np.ptp(Z), 1.0)
    ax.set_box_aspect((np.ptp(xs), np.ptp(ys), zr), zoom=float(o.get("zoom", 1.35)))
    ax.set_xlim(xs[0], xs[-1]); ax.set_ylim(ys[0], ys[-1])
    ax.set_axis_off()
    title = sc.spec.title
    sub = sc.spec.subtitle or f"{exag:.0f}× vertical exaggeration"
    fig.text(0.06, 0.92, title, color=theme["tilted_text"], fontsize=20, family=FONT_DISPLAY, weight="bold")
    fig.text(0.06, 0.885, sub, color=theme["tilted_subtext"], fontsize=10)
    _credits(sc)
    fig.text(0.985, 0.015, " · ".join(sc.credits), color=theme["tilted_subtext"], fontsize=6.5, ha="right", alpha=0.8)
    if orbit_gif:
        from matplotlib.animation import PillowWriter
        writer = PillowWriter(fps=int(o.get("fps", 18)))
        az0 = o.get("view_azim", -90)
        Path(orbit_gif).parent.mkdir(parents=True, exist_ok=True)
        with writer.saving(fig, str(orbit_gif), dpi=dpi):
            for k in range(frames):
                ax.view_init(elev=o.get("view_elev", 42), azim=az0 + 360 * k / frames)
                writer.grab_frame(facecolor=bg)
        plt.close(fig)
        return [Path(orbit_gif)]
    return _save(fig, outputs, bg)


# ---------------------------------------------------------------- pyvista (optional)
def render_pyvista(sc: Scene, theme, outputs, size, dpi):
    try:
        import pyvista as pv
    except ImportError:
        print("PyVista is not installed (pip install pyvista); falling back to the matplotlib tilted3d style.",
              file=sys.stderr)
        return render_tilted3d(sc, theme, outputs, size, dpi)
    o = _opts(sc)
    dem, res, xs, ys, z, zc, rgb, exag = _tilted_setup(sc, theme, size, dpi, max_cells=900)
    X, Y = np.meshgrid(xs, ys)
    grid = pv.StructuredGrid(X, Y, zc * exag)
    grid.point_data["rgb"] = (rgb[..., :3] * 255).astype(np.uint8).reshape(-1, 3, order="F")
    pl = pv.Plotter(off_screen=True, window_size=(int(size[0] * dpi), int(size[1] * dpi)))
    pl.set_background(theme["tilted_bg"])
    pl.add_mesh(grid, scalars="rgb", rgb=True, smooth_shading=True, lighting=True)
    for kind, obj, parts in overlay_lines(sc):
        for xy in parts:
            if len(xy) < 2:
                continue
            xy = densify_xy(xy, res)
            zz = np.clip(np.nan_to_num(z_along(sc, dem, xy)), 0, None) * exag + 0.01 * np.ptp(zc * exag)
            pl.add_lines(np.c_[xy, zz], color=theme["terrain_border"] if kind == "border" else theme["terrain_line"],
                         width=2, connected=True)
    light = pv.Light(position=(xs[0], ys[-1], np.ptp(xs)), focal_point=(np.mean(xs), np.mean(ys), 0), intensity=1.0)
    pl.add_light(light)
    try:
        pl.enable_shadows()
    except Exception:
        pass
    pl.camera_position = "xy"
    pl.camera.elevation = -(90 - o.get("view_elev", 42))
    pl.camera.zoom(float(o.get("zoom", 1.2)))
    written = []
    for out in outputs:
        out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
        pl.screenshot(str(out.with_suffix(".png")))
        written.append(out.with_suffix(".png"))
    pl.close()
    return written


# ---------------------------------------------------------------- entry points
def _save(fig, outputs, bg):
    written = []
    for out in outputs:
        out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out, facecolor=bg)
        written.append(out)
    plt.close(fig)
    return written


def render_terrain(spec: Spec, outputs, orbit_gif=None):
    register_fonts()
    theme = get_theme(spec.theme)
    style = (spec.terrain or {}).get("style", "hillshade")
    size = spec.options.get("size_in", [10, 10])
    dpi = spec.options.get("dpi", 150)
    sc = build_scene(spec, size_in=size)
    if style == "ridgeline":
        return render_ridgeline(sc, theme, outputs, size, dpi)
    if style == "tilted3d":
        return render_tilted3d(sc, theme, outputs, size, dpi, orbit_gif=orbit_gif)
    if style == "pyvista":
        return render_pyvista(sc, theme, outputs, size, dpi)
    if style == "hillshade":
        from .render_static import render
        return render(spec, outputs)
    raise ValueError(f"Unknown terrain style {style!r}: ridgeline | hillshade | tilted3d | pyvista | none")
