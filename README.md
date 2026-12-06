# GeoPlots

Offline maps of **geodesic distances**, **distance rings around a country's border** and **terrain**.
Output is PNG, SVG or PDF from matplotlib, a single self-contained interactive HTML file from Leaflet, or a GIF.

Everything runs without a network once the Python packages are installed. Map data, elevation, fonts
and JavaScript libraries are all in this folder. There are no tile servers, CDNs, web fonts or geocoding services.

| | |
|---|---|
| ![India rings](docs/reference/smoke_test_output.png) | ![Ridgeline](docs/reference/terrain_ridgeline.png) |

## Showcase

Specs in `configs/showcase/`; render with `python -m geoplots render configs/showcase/*.toml`.

| | |
|---|---|
| ![Dubai globe](docs/showcase/dubai_globe.jpg) **Orthographic globe**: great circles from Dubai; routes to New York and Sydney run over the horizon | ![Russia](docs/showcase/russia_accurate.jpg) **Accurate mode**: Russia's rings buffered piecewise in local projections across 10,000 km |
| ![Himalaya](docs/showcase/himalaya_hillshade.jpg) **Shaded relief** with a border ring and geodesic lines | ![Italy](docs/showcase/italy_ridgeline.jpg) **Ridgeline** with an elevation-tinted fill (neon theme) |
| ![Chile](docs/showcase/chile.jpg) **Inward rings**: how much of Chile lies more than 25 / 50 / 100 km from its edge | ![Japan](docs/showcase/japan_tilted3d.jpg) **Tilted 3D** with the offshore ring draped over the sea |

An orbiting 3D GIF: `python -m geoplots animate configs/examples/india_tilted3d.toml -o out/india_orbit.gif`.

## Install (one time, needs the network)

```bash
./scripts/install.sh              # macOS / Linux
```
```powershell
.\scripts\install.ps1             # Windows PowerShell
```

Each script creates `.venv` with Python 3.10 or newer, then installs `requirements.txt`
(numpy, shapely, pyproj, matplotlib, pillow) and installs GeoPlots itself with `pip install -e .`.
Nothing else is downloaded, now or later.

## Quick start

```bash
source .venv/bin/activate                    # Windows: .venv\Scripts\activate

python -m geoplots render configs/examples/*.toml           # every example map into out/
python -m geoplots rings --country Japan --rings 50,100,200 --theme paper -o out/japan.png
python -m geoplots distance "Delhi" "London" --theme neon -o out/del-lon.html
python -m geoplots near --lat 26.9 --lon 70.9 --country IND
python -m geoplots list countries --filter swi
python -m geoplots list cities --filter london
python -m geoplots terrain --country Nepal --style ridgeline --theme paper -o out/nepal.png
python -m geoplots terrain --country Switzerland --style tilted3d --exaggeration 4 -o out/swiss.png
python -m geoplots animate configs/examples/india.toml -o out/india.gif
python -m pytest -q
```

`near` prints the distance from a point to the nearest border point, and where that point is:

```
(26.9000, 70.9000) is inside India, 84.4 km from the nearest border point at (26.5301, 70.1581), bearing 241°.
```

Place names are looked up in Natural Earth's populated places. Where several places share a name,
the most populous one is used, so `London` means London, UK. You can name the country with
`"London, CAN"`, or give coordinates as `"51.5,-0.12"` (lat,lon). A misspelt name gets suggestions,
for example `Unknown place 'Mumbay'. Did you mean: … Mumbai …?`.

## Commands

| Command | What it does |
|---|---|
| `render SPEC.toml [...] [-o FILE]` | Render map specs. Outputs come from the spec's `output` list or from `-o` (repeatable). |
| `rings --country X --rings 100,250 [--inner 10,20] [--border full\|land\|coast] [--parts all\|mainland] [--accurate] [--point NAME]` | Quick border-ring map. |
| `distance PLACE PLACE [...]` | Prints each leg's distance (km and mi) and initial bearing. With `-o`, also draws the map. |
| `near --lat --lon --country [--border]` | Distance from a point to a country's border. |
| `list countries\|cities [--filter TEXT]` | Search the bundled data. |
| `terrain --country X --style ridgeline\|hillshade\|tilted3d\|pyvista` | Quick terrain map. Add `--orbit out/x.gif` for a rotating tilted-3D GIF. |
| `animate SPEC.toml -o out/x.gif` | Rings grow from 0 to the largest radius in about 3 s at 20 fps. For a tilted3d spec, an orbit instead. |

The output type follows the file extension: `.png`, `.svg`, `.pdf`, `.html` or `.gif`.
Common flags are `--theme`, `--title`, `--subtitle`, `--projection`, `--scale`, `--dpi` and `--size W,H` (inches).

## Map spec (TOML)

```toml
title = "India · distance from border"
subtitle = "Rings at 100 / 250 / 500 km"
theme = "midnight"            # midnight | paper | neon | atlas | mono
output = ["out/india.png", "out/india.html"]
scale = "50m"                 # 110m | 50m | 10m | auto (auto picks by map width)
projection = "auto"           # auto | aeqd | lambert | orthographic | mercator | robinson
# center = [lon, lat]         # optional: override the view centre

[country]
name = "India"                # or code = "IND"
border = "full"               # full (outline incl. coast) | land (land borders only) | coast
parts = "all"                 # all | mainland (largest polygon only: no island bubbles)
rings_out_km = [100, 250, 500]
rings_in_km = [100, 200]      # inward rings, labelled with the % of the country still farther in
ring_style = "gradient"       # gradient | lines | bands
# accurate = true             # piecewise local-AEQD buffers (for very large countries)

[[points]]
name = "Delhi"                # looked up in populated places …
[[points]]
name = "Custom spot"          # … or given explicitly
lat = 15.30
lon = 74.12

[[lines]]
from = "Delhi"                # a [[points]] name or any place name
to = "Mumbai"
label = "auto"                # "1,158 km · 204°"; any text; or "" for none

[options]
show_cities_min_pop = 1_000_000   # 0 hides cities; leave out to choose by map size
show_states = false
graticule = true
scale_bar = true
north_arrow = false
lakes = true
rivers = false
legend = true
ring_label_bearing = 225      # ring labels go where each ring crosses this bearing (SW); collisions are avoided
pad_km = 0                    # extra view padding around the country
margin = 0.08
pov = "auto"                  # auto | default | ind (boundary point of view)
dpi = 200
size_in = [10, 10]

# Optional: side-by-side variants that override keys of [country]
# [[panels]]
# title = "Mainland only"
# parts = "mainland"
# [[panels]]
# title = "All parts"
# parts = "all"

# Optional terrain, see below
# [terrain]
# style = "hillshade"
```

The example specs are in `configs/examples/`:

| Spec | Shows |
|---|---|
| `india.toml` | 100/250/500 km rings, Delhi–Mumbai and Delhi–Chennai arcs, midnight theme |
| `switzerland.toml` | inward rings at 10/20/40 km from the land border, paper theme, 10m data |
| `japan.toml` | 50/100/200 km rings with every island's bubble, neon theme |
| `world.toml` | London → Tokyo → Sydney great circles on Robinson, atlas theme |
| `greece.toml` | coast-only rings, mainland vs all parts side by side, mono theme |
| `india_ridgeline.toml` | ridgeline "India & the Himalaya" |
| `india_hillshade.toml` | shaded relief with rings and a distance arc |
| `india_tilted3d.toml` | tilted 3D relief with draped rings |
| `nepal_ridgeline.toml` | ridgeline in the paper theme |
| `switzerland_hillshade.toml` | shaded relief in the atlas theme |

## How the geometry is done

- **Distances and bearings** come from `pyproj.Geod(ellps="WGS84").inv`. Lat/lon is never treated as flat.
- **Arcs** come from `Geod.npts` (64 to 128 points). They are split at the antimeridian, or at the
  seam of the chosen projection, so they never streak across the map.
- **Border buffers** are computed in metres, in an azimuthal equidistant (AEQD) projection centred on the country.
  For very large countries (Russia, Canada, USA, China, Brazil, Australia) GeoPlots warns that AEQD distorts
  far from the centre. In that case use `accurate = true` (or `--accurate`). That option densifies the border,
  buffers each tile in its own local AEQD, and unions the pieces.
- **Border modes.** `full` is the polygon edge. `land` takes the lines of `admin_0_boundary_lines_land`
  that run along the country, or the edges shared with neighbours under the India point of view.
  `coast` is the outline minus the land border.
- **Inward rings** use `polygon.buffer(-d)`, or for line borders the country minus the line buffer.
  Each one reports how much of the country's area remains.
- **Point to border.** `nearest_points` finds the nearest point in an AEQD centred on the query point itself,
  where every distance from the point is exact. The result is then checked with `Geod.inv`.
- **India.** For `IND`, GeoPlots uses `data/naturalearth/pov/10m_admin_0_countries_ind.geojson` (India's
  official boundary depiction) for India and its neighbours. Pass `pov = "default"` in `[options]`
  (or `--pov default`) to use the standard Natural Earth boundaries instead.

## Themes

`midnight` (deep navy, plasma rings, glowing cyan arcs), `paper` (warm off-white, ink colours, thin dashed rings),
`neon` (near-black with magenta/cyan multi-pass glow), `atlas` (pale-blue ocean, beige land, graticule)
and `mono` (greyscale for print).

Two themes use the Forsvaret colour palette ("Forsvarets farger"), with the exact hex values from
the palette PDF. The colours are defined once as `FORSVARET` in `geoplots/styles.py`:

- `forsvaret` (light): Lys grønn background, Lys blå sea, Beige neighbours, rings in
  Deep ocean → Seagreen → Sky, routes in Soil, and terrain in Freshwater → Cold breeze → Beige → Earth.
- `forsvaret_natt` (dark): Sort background, Deep ocean country fill with a Light sky edge, glowing rings in
  Gul → Koral → Lavender, routes in Gul, and Teal / Seagreen neighbours.

Example: `configs/showcase/norge.toml`, or
`python -m geoplots rings --country Norway --parts mainland --rings 50,150,300 --theme forsvaret_natt -o out/norge.png`.

The kit includes no Inter Light weight, so `paper` gets its restraint from colour and thin lines
in Inter Regular instead.

**Adding a theme.** Themes are plain dicts in `geoplots/styles.py`. Copy an entry of `THEMES`, give it a new key
and change the values. Keys you leave out are filled from `BASE`. The main keys are:

| Keys | Used for |
|---|---|
| `bg`, `ocean`, `land`, `neighbour`, `neighbour_edge`, `country`, `country_edge` | base map colours |
| `ring_cmap` (a matplotlib name or a list of colours), `ring_cmap_range`, `ring_ls`, `ring_lw`, `band_alpha` | rings |
| `glow`, `glow_passes` | multi-pass glow strokes: each pass is (width multiplier, alpha) |
| `line`, `point`, `label`, `label_halo`, `title`, `subtitle`, `credit` | arcs, markers and text |
| `terrain_land`, `terrain_sea` (colour lists), `terrain_overlay`, `terrain_border`, `ridge_bg`, `ridge_line`, `tilted_bg`, `tilted_sea` | terrain |

Fonts are registered from `vendor/fonts/*.ttf`. System fonts are never used.

## Terrain

Add a `[terrain]` table to any spec. Rings, borders, points and arcs from the other sections are
drawn on top in every style.

```toml
[terrain]
style = "hillshade"     # ridgeline | hillshade | tilted3d | pyvista | none
# source = "data/elevation/world_etopo1_10arcmin.npz"   # force a grid
```

| Style | Options |
|---|---|
| `ridgeline`: horizontal lines lifted by elevation, drawn far to near with hidden lines, bright over land and faint over sea | `line_count` (120), `height_scale` (multiplier on an automatic scale, 1.0), `line_width` (0.8), `color`, `sea = "faint"\|"hidden"\|"same"`, `fill_gradient`, `draw_border` |
| `hillshade`: `LightSource.shade` with separate land and sea colormaps and a hard edge at 0 m | `azimuth` (315), `altitude` (40), `vert_exag` (automatic), `blend = "soft"\|"overlay"\|"hsv"` |
| `tilted3d`: `plot_surface` with a flat-coloured sea and draped rings and borders | `exaggeration` (true vertical scale factor; automatic if omitted), `view_elev` (42), `view_azim` (-90), `zoom` (1.35), `min_cells` (160) |
| `pyvista` (optional, `pip install pyvista`): real lighting, shadows and smooth shading, off screen | same as tilted3d. Falls back to tilted3d with a message if PyVista is missing. |

The HTML version of a terrain spec gets a shaded-relief image overlay.
"Elevation: NOAA ETOPO" is added to the credits automatically.

**Elevation data.** GeoPlots uses the sharpest world grid present in `data/elevation/`, in this order:
`world_etopo2022_30s.npz` (~0.9 km), then `world_etopo2022_60s.npz` (~1.8 km), then the bundled
`world_etopo1_10arcmin.npz` (~18 km, smoothed). The bundled grid suits country and continent scale.
For small countries it is soft, and Everest reads about 5,900 m instead of 8,849 m.
For a sharper grid, run this once while online:

```bash
pip install h5py
python scripts/fetch_elevation.py              # ~1.8 km grid (0.5 GB download)
python scripts/fetch_elevation.py --res 30     # ~0.9 km grid (1.6 GB download)
```

Large grids are unpacked once into `data/elevation/cache/` and then memory-mapped, so only the
rows a map needs are read. Grid resolution follows the output size (roughly one cell per 1 to 2 pixels),
and the grid is never finer than the source. The one exception is tilted3d: when the source has
fewer than `min_cells` cells across the view, it is sampled bilinearly to give a smooth rather than blocky surface.
That interpolates and adds no detail. Only numpy is needed; there is no scipy or GDAL.

## Interactive HTML

Each HTML output is a single file, typically 1.3 to 3 MB. Leaflet, Turf, the Leaflet CSS images and the
Inter fonts are inlined, and there is no tile layer. The basemap is built from Natural Earth layers that are
clipped to the view and simplified. Inside the page you can:

- hover rings for "250 km from border", and click arcs for distance (km and mi) and bearing;
- click a point to see its distance to the border;
- use **Measure**: click two points to get a geodesic arc and its distance (`turf.greatCircle`, `turf.distance`);
- use **Border distance**: click anywhere to get the distance to the nearest border point
  (`turf.pointToLineDistance`), plus whether you clicked inside or outside the country;
- press **Clear** to remove the measurements.

The tests check that no HTML output contains a network fetch. The only literal URLs left are the SVG
namespace and attribution or licence text inside the vendored libraries.

## Project layout

```
geoplots/        data.py  geo.py  scene.py  spec.py  styles.py  render_static.py  render_web.py
                 animate.py  terrain.py  render_terrain.py  __main__.py
configs/examples/   example specs (one per feature)
configs/showcase/   larger showcase maps
tests/              pytest suite (offline)
scripts/            install.sh, install.ps1, fetch_elevation.py
docs/               build prompt (PROMPT.md), reference/ scripts + images, showcase/ gallery
data/ vendor/       bundled map data, elevation, fonts, JS libraries
```

## Credits and licences

- **Natural Earth** vector data, public domain (`data/naturalearth/LICENSE-naturalearth.md`).
- **Elevation**: the bundled grid is NOAA ETOPO1 via Fatiando a Terra's `earth-topography-10arcmin`,
  CC-BY 4.0 (doi:10.5281/zenodo.5882203). The optional ETOPO 2022 grid is from NOAA NCEI and is public domain.
- **Leaflet** 1.9.4, BSD-2-Clause (`vendor/js/leaflet/LICENSE`).
- **Turf.js** 7.4, MIT (`vendor/js/turf/LICENSE`).
- **Inter** and **Inter Display**, SIL Open Font License (`vendor/fonts/Inter-LICENSE.txt`).
