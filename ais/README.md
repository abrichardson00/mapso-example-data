# AIS: one day of vessel traffic in US waters

The data behind mapso's *Vessel tracks* example
([examples/17_click_to_track.py](https://github.com/abrichardson00/mapso/blob/main/examples/17_click_to_track.py)):
AIS positions broadcast in US waters on 2023-06-01.

- `vessels/` - a mapso tile set: each of ~20,000 vessels at its last reported position
  that day, with its name, type, IMO, speed and distance sailed. Read it with
  `Map.add_tiles("vessels", "https://raw.githubusercontent.com/abrichardson00/mapso-example-data/main/ais/vessels")`.
- `tracks.parquet` - each vessel's track that day in hourly pieces (GeoParquet,
  EPSG:4326), sorted by `mmsi` in 2048-row groups, so `WHERE mmsi = ...` over HTTP reads
  the footer and one row group (about 200 KB) instead of the 28 MB file.

Tracks are split into legs where a vessel went silent for over an hour or jumped further
than it could have sailed (a bad GPS fix), simplified to ~5 m with coordinates trimmed to
~1 m.

Source: [Marine Cadastre AIS](https://coast.noaa.gov/htdata/CMSP/AISDataHandler/)
(NOAA / BOEM), public domain.

## Rebuilding

`build.py` downloads the day (~340 MB zip, cached in mapso's `data/large/`) and rewrites
`vessels/` and `tracks.parquet`. It needs a mapso checkout next to this repository (or
`MAPSO_REPO=/path/to/mapso`) and runs in its environment:

    uv run --project ../mapso python ais/build.py

Rebuild after a mapso change to the tile set format (`tileset.json`'s version) or to how
tiles are built.
