# Build prompt: GeoPlots (offline map plotting toolkit)

> Paste everything below the line into a coding agent (Claude Code or similar), run from the root of this folder.

---

You are building **GeoPlots**, a small Python project that renders good-looking maps showing:

1. **Point-to-point measurements**: geodesic (great-circle) distance between places, plus optional bearing and a curved arc.
2. **Distance rings from a country's border**: outward rings (e.g. 100/250/500 km beyond the border) and inward rings (how far inside the country a place is from its border).

**Hard constraint: the maps must be made fully offline.** The one exception is installing the Python packages in `requirements.txt` with `pip install`, which happens once. Nothing else may touch the network at build time or run time: no CDNs, no tile servers, no `geopy` geocoding, no web fonts, no `folium` (it loads Leaflet from a CDN). Everything you need is already in this folder.

## What's already in the folder (do not re-download)

```
requirements.txt              numpy, shapely>=2, pyproj>=3.6, matplotlib, pillow
vendor/js/leaflet/            Leaflet 1.9.4 (leaflet.js, leaflet.css, images/)
vendor/js/turf/turf.min.js    Turf.js 7.4 (browser geodesic math)
vendor/fonts/                 Inter + Inter Display (.ttf for matplotlib, .woff2 for HTML)
data/naturalearth/{110m,50m,10m}/*.geojson   Natural Earth vector layers (public domain)
data/naturalearth/pov/10m_admin_0_countries_ind.geojson   India's official point-of-view boundaries
reference/smoke_test.py       Working, verified example: India rings + Delhi–Mumbai arc
reference/smoke_test_output.png
data/elevation/world_etopo1_10arcmin.npz   World land height + sea depth (metres), ~18 km grid, numpy-only
data/elevation/world_etopo2022_60s.npz    (optional, created by scripts/fetch_elevation.py: world grid at ~1.8 km, or _30s at ~0.9 km)
scripts/fetch_elevation.py    One-time online download of the sharper NOAA ETOPO 2022 world grid
reference/terrain_reference.py   Working, verified examples: ridgeline, hillshade + rings, tilted 3D
reference/terrain_*.png       Their outputs
```

Layers available. 110m and 50m have all of these. 10m has only the starred ones.
`admin_0_countries`\*, `admin_0_boundary_lines_land`\*, `coastline`\*, `populated_places_simple`\*, `land`, `ocean`, `lakes`, `rivers_lake_centerlines`, `graticules_10`, `geography_regions_points`. 50m also has `admin_1_states_provinces` and `geography_marine_polys`.

Useful country properties: `ADM0_A3`, `ISO_A3` (can be `-99`, so prefer `ADM0_A3`), `NAME`, `NAME_LONG`, `CONTINENT`. Populated places: `name`, `nameascii`, `adm0_a3`, `latitude`, `longitude`, `pop_max`, `featurecla`.

**Start by reading and running `reference/smoke_test.py` and `reference/terrain_reference.py`.** It shows the working approach to projection, buffering, geodesic lines and fonts. Build the project by generalising it.

## Setup

Provide `scripts/install.sh` (macOS/Linux) and `scripts/install.ps1` (Windows). Each script should:
- create `.venv` with Python 3.10 or newer,
- run `pip install -r requirements.txt`, then `pip install -e .`,
- after installing, need no further network access.

## Package layout

```
geoplots/
  __init__.py
  __main__.py        CLI entry: python -m geoplots ...
  data.py            load layers, find countries/cities by name or code, cache parsed GeoJSON
  geo.py             projections, geodesic distance/arcs, border buffers, point-to-border distance
  styles.py          theme definitions (see below), font registration
  render_static.py   matplotlib renderer → PNG/SVG/PDF
  render_web.py      self-contained HTML renderer using vendored Leaflet (no tiles)
  animate.py         optional GIF of rings growing outward (matplotlib + Pillow)
  terrain.py         load DEMs, pick the best-resolution source, resample to the map projection, hillshade
  render_terrain.py  ridgeline, hillshade, tilted 3D (matplotlib), and optional PyVista renderer
configs/examples/*.toml   example map specs
tests/
pyproject.toml
README.md
```

## Geodesy rules (correctness matters most)

- **Distances** come from `pyproj.Geod(ellps="WGS84").inv(...)`, which gives metres and bearings. Never use Euclidean distance on lat/lon.
- **Arcs** come from `Geod.npts` (64–128 points). Split at the antimeridian when longitudes cross ±180.
- **Border buffers** must be computed in an **azimuthal equidistant (AEQD)** projection centred on the country's centroid: `+proj=aeqd +lat_0=<lat> +lon_0=<lon> +datum=WGS84 +units=m`. Buffer in metres, then reproject. Never buffer in degrees. For very large countries (Russia, Canada, USA, China, Brazil, Australia), warn that AEQD distortion grows far from the centre. As a better option, implement `--accurate`: densify the border and buffer piecewise using local AEQD projections centred on tiles of the border, then union the pieces.
- **Coordinate transforms**: use `shapely.transform(geom, fn, interleaved=False)` with a `pyproj.Transformer(always_xy=True)`. `shapely.ops.transform` is deprecated in Shapely 2.2.
- **What counts as "the border"** must be configurable:
  - `border: full`: the country polygon edge, coastline included (default).
  - `border: land`: only land boundaries with neighbours, from `admin_0_boundary_lines_land`. Buffer these lines rather than the polygon.
  - `border: coast`: coastline only.
  - `parts: all | mainland`: `mainland` keeps only the largest polygon, so distant islands don't create extra ring bubbles.
- **Inward rings**: use `polygon.buffer(-d)`, and show the remaining area as a percentage of the country.
- **Point-to-border distance**: given a lat/lon, report the distance to the nearest border point in km, plus the location of that nearest point. Use `shapely.ops.nearest_points` in AEQD, then verify with `Geod.inv`.
- **Boundaries for India**: if the country is India (`IND`), default to `data/naturalearth/pov/10m_admin_0_countries_ind.geojson` (India's official boundary depiction) and allow `--pov default` to override. Mention this in the README.

## Map spec format (TOML)

```toml
title = "India · distance from border"
subtitle = "Rings at 100 / 250 / 500 km"
theme = "midnight"            # see themes
output = ["out/india.png", "out/india.html"]
scale = "50m"                 # 110m | 50m | 10m (auto: pick by map extent)
projection = "auto"           # auto | aeqd | lambert | orthographic | mercator | robinson

[country]
name = "India"                # or code = "IND"
border = "full"
parts = "all"
rings_out_km = [100, 250, 500]
rings_in_km = [100, 200]
ring_style = "gradient"       # gradient | lines | bands

[[points]]
name = "Delhi"                # resolve from populated_places, or give lat/lon
[[points]]
name = "Mumbai"
[[points]]
name = "Custom spot"
lat = 15.30
lon = 74.12

[[lines]]
from = "Delhi"
to = "Mumbai"
label = "auto"                # "1,144 km · 207°"

[options]
show_cities_min_pop = 1_000_000
show_states = false
graticule = true
scale_bar = true
north_arrow = false
dpi = 200
size_in = [10, 10]
```

CLI:

- `python -m geoplots render configs/examples/india.toml`
- quick mode: `python -m geoplots rings --country Japan --rings 50,100,200 --theme paper -o out/japan.png`
- quick mode: `python -m geoplots distance "Delhi" "London" --theme neon -o out/del-lon.html`
- `python -m geoplots near --lat 26.9 --lon 70.9 --country IND` prints the distance to the border
- `python -m geoplots list countries|cities --filter <text>`

Unknown place names should suggest the closest matches using `difflib.get_close_matches`.

## Themes (in `styles.py`, data-driven dicts)

Each theme sets the background, land, ocean, neighbour fill, borders, ring colormap, ring line style, glow on or off, label colours and fonts. Ship at least these:

- **midnight**: deep navy background, plasma-gradient rings, glowing cyan arcs. Match `reference/smoke_test_output.png`.
- **paper**: warm off-white background with muted ink colours, thin dashed rings, and serif-like restraint. Use Inter Light weights to keep the look restrained.
- **neon**: near-black background, magenta and cyan glow with multi-pass strokes on lines and rings.
- **atlas**: classic pale-blue ocean, beige land, graticule and halo labels.
- **mono**: greyscale for print.

Styling techniques to implement:
- **Glow**: draw the same line 3× with increasing width and decreasing alpha.
- **Ring bands**: fill each ring band, i.e. the difference between consecutive buffers, with a colormap step at low alpha.
- **Labels**: put a halo behind map labels (`matplotlib.patheffects.withStroke`). Place ring labels where the ring boundary is nearest a chosen bearing (default SW) so they don't collide.
- **Context**: draw neighbouring countries in a muted fill and clip all layers to the view extent plus a margin.
- **Furniture**: a title and subtitle in Inter Display, a scale bar computed in metres, and a small credit line: "Data: Natural Earth".
- **Fonts**: register them from `vendor/fonts/*.ttf` via `matplotlib.font_manager.fontManager.addfont`. Never rely on system fonts.

## Interactive HTML renderer (offline)

Output a **single self-contained `.html` file**:
- Inline `leaflet.js`, `leaflet.css` and `turf.min.js` as `<script>`/`<style>` text. Inline Leaflet's marker images as data URIs, or use `circleMarker`, which needs no images. Embed the Inter woff2 files as base64 `@font-face`.
- **No tile layer.** Build the basemap from the GeoJSON layers: ocean, land, neighbours, lakes and graticule. Pre-clip the layers to the view and simplify them, e.g. `shapely.simplify` in projected units, so the file stays small. Aim for under 5 MB.
- Show rings as GeoJSON polygons with tooltips such as "250 km from border".
- Draw lines as geodesic arcs computed in Python and add popups showing distance (km and mi) and initial bearing.
- **Live measure tool**: click two points on the map to draw a geodesic arc with its distance, computed with Turf `turf.greatCircle` and `turf.distance`. Add a clear button.
- **Live border distance**: on click, show the distance to the nearest border using Turf `pointToLineDistance` against the border lines.
- Use a theme-matched background colour and a legend box.
- Verify the file opens with networking disabled. Grep the output for `http` and make sure nothing except comments or attribution text remains.

## Animation (optional, after the core works)

`python -m geoplots animate configs/examples/india.toml -o out/india.gif` should grow the rings from 0 to the maximum over about 3 s at 20 fps, using `matplotlib.animation.PillowWriter`.

## Terrain maps (elevation)

**Data loading** (`terrain.py`):
- Load `.npz` grids with numpy only. `z[i, j]` is at `(lat[i], lon[j])`, both ascending.
- Use the sharpest world grid present: `world_etopo2022_30s.npz`, then `world_etopo2022_60s.npz`, then the bundled `world_etopo1_10arcmin.npz`. All are whole-world grids with no per-region files. Load large grids with `np.load(..., mmap_mode="r")` where possible and slice only the view window before resampling.
- Allow `elevation = "path.npz"` in the spec to force a file.
- Resample onto a regular metre grid in the map projection (AEQD by default) with bilinear sampling, as in `terrain_reference.py`.
- Choose the grid resolution from the output size, roughly one cell per 1–2 output pixels and never finer than the source data.
- No scipy or GDAL needed for the core. Keep it that way.

**Styles** (`[terrain] style = "ridgeline" | "hillshade" | "tilted3d" | "none"` in the spec):
- **ridgeline**: rows of horizontal lines, each offset upward by elevation. Draw from far (north) to near, filling under each line with the background colour so nearer ridges hide farther ones.
  - Draw land segments bright and sea segments faint, so coastlines appear.
  - Options: `line_count` (default ~120), `height_scale`, `line_width`, `color`, `sea = "faint" | "hidden" | "same"`, `fill_gradient` (shade the fill under each line by elevation).
  - Rings and borders can be drawn as lines that follow the ridge height, i.e. sample z along them and apply the same offset.
- **hillshade**: `matplotlib.colors.LightSource.shade`.
  - Use separate land and sea colormaps, with a hard edge at 0 m.
  - Options: `azimuth` (315), `altitude` (40), `vert_exag`, `blend = "soft" | "overlay" | "hsv"`.
  - Draw rings, borders, cities and distance arcs on top, with halo labels.
  - Every theme needs terrain colours; add land and sea colormaps to each theme dict.
- **tilted3d**: `Axes3D.plot_surface` with `facecolors` from LightSource.
  - Options: `exaggeration` (e.g. 25 at country scale, 3–5 at city scale), `view_elev`, `view_azim`, `zoom`.
  - Colour the sea a flat colour so lowland plains are not mistaken for sea.
  - Drape rings and borders: sample z along each line and lift it slightly above the surface.
  - Use `fig.subplots_adjust(0,0,1,1)` and `set_box_aspect(..., zoom=)` to avoid empty margins.
  - Cap the grid at about 300×300 cells, or matplotlib gets slow.
- **pyvista** (optional, `pip install pyvista`): the same scene with real lighting, shadows and smooth shading via `pv.StructuredGrid` and `plotter.screenshot`.
  - Use `off_screen=True`.
  - Fall back to tilted3d with a clear message if PyVista is missing.
- **animate**: for tilted3d, an orbit GIF that rotates the azimuth through 360° in about 72 frames.

**CLI additions**:
- `python -m geoplots terrain --country Nepal --style ridgeline --theme paper -o out/nepal.png`
- `python -m geoplots terrain --country Switzerland --style tilted3d --exaggeration 4 -o out/swiss.png`
- In TOML: a `[terrain]` table with `style`, `source`, and style-specific options. Rings, points and lines from the other sections are drawn on top in every style.

**Credits**: add "Elevation: NOAA ETOPO" to the credit line automatically.

## Example configs to ship

- India: 100/250/500 km rings, Delhi–Mumbai and Delhi–Chennai lines, midnight theme.
- Switzerland: inward rings at 10/20/40 km, land border only, paper theme, 10m scale.
- Japan: outward rings at 50/100/200 km, `parts = "all"` to show the island bubbles, neon theme.
- A world-scale distance demo: London → Tokyo → Sydney arcs on an orthographic or Robinson projection, atlas theme.
- Greece: coast-only rings with mainland vs all-parts variants shown side by side.
- Terrain: India + Himalaya ridgeline (match `reference/terrain_ridgeline.png`), India hillshade with rings (match `terrain_hillshade_rings.png`), India tilted 3D (match `terrain_tilted3d.png`), Nepal ridgeline in the paper theme, Switzerland hillshade in the atlas theme.

## Tests (pytest, offline)

- Delhi (77.21, 28.61) to Mumbai (72.88, 19.08) ≈ **1,144 km** ±5.
- London (−0.1276, 51.5072) to New York (−74.006, 40.7128) ≈ 5,585 km ±5.
- The area of a 100 km outward buffer around a test circle matches the analytic value within 1%.
- A point inside India, e.g. Nagpur, has a positive inward border distance, and the nearest-border point lies on the boundary.
- Every example config renders to PNG and HTML without exceptions, and the HTML contains no `http(s)://` fetches.
- Antimeridian: Fiji and the Auckland → Los Angeles arc render without horizontal streaks.
- Terrain: the bilinear sample at Mount Everest (86.925, 27.988) from the bundled grid is above 4,500 m; the bundled grid is smoothed, so it reads well below 8,849 m. Sea points read below 0, and every terrain style renders for India and Switzerland.

## Definition of done

1. After the one-time `pip install`, everything runs with networking disabled.
2. `python -m geoplots render` produces all example maps into `out/`.
3. All tests pass.
4. README covers install, CLI usage, the spec format, themes, terrain styles, `scripts/fetch_elevation.py`, how to add a theme, and data credits. The bundled elevation is ETOPO1 via Fatiando a Terra, CC-BY 4.0; ETOPO 2022 is public domain. Natural Earth is public domain. Leaflet uses BSD-2, Turf MIT and Inter OFL; the licence files are in `vendor/`.
5. Open each output PNG and check it visually for clipped labels, overlapping ring labels, missing fonts (warnings like `findfont`) and ring distortion. Fix any problems before finishing.
