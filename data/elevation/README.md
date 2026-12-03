# Elevation data

`world_etopo1_10arcmin.npz` holds whole-world land height and sea depth in metres, on a grid of about 18 km cells. You need only numpy to load it:

    d = np.load("world_etopo1_10arcmin.npz"); z, lat, lon = d["z"], d["lat"], d["lon"]   # z[i, j] at (lat[i], lon[j])

The grid is good for country and continent scale. It looks soft for small regions. For sharper terrain everywhere, run
`python scripts/fetch_elevation.py` once while online. It saves NOAA's ETOPO 2022 world grid here as
`world_etopo2022_60s.npz` (~1.8 km), or `_30s` (~0.9 km) with `--res 30`.

Credits: NOAA ETOPO1 (public domain), via Fatiando a Terra's `earth-topography-10arcmin` v1 (CC-BY 4.0,
https://github.com/fatiando-data/earth-topography-10arcmin). DOI: 10.5281/zenodo.5882203.
