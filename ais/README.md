# AIS: five days of vessel traffic in US waters

The data behind mapso's *Vessel trajectories* example
([examples/17_vessel_trajectories.py](https://github.com/abrichardson00/mapso/blob/main/examples/17_vessel_trajectories.py)):
AIS positions broadcast in US waters from 2023-06-01 to 2023-06-05.

- `recent/` - a mapso tile set: every vessel's trajectory over the last 2 hours that it moved
  (~12,000 vessels, ~128,000 5-minute pieces, each with its `minutes` since the window's
  start and `distance_km`). Read it
  with `Map.add_tiles("recent", "https://raw.githubusercontent.com/abrichardson00/mapso-example-data/main/ais/recent")`.
- `vessels.parquet` - one row per vessel (~29,000): its last position, name, type, IMO,
  length, speed and distance sailed over the five days, sorted by `mmsi` in 2048-row
  groups, so looking up a few vessels reads a row group each.
- `trajectories/trajectories_0.parquet` ... `trajectories_4.parquet` - every vessel's trajectory in hourly
  pieces (GeoParquet, EPSG:4326), split by vessel into five files of consecutive MMSI
  ranges (~15 MB each), sorted by `mmsi` in 2048-row groups. A vessel's five days are
  therefore contiguous, and `WHERE mmsi IN (...)` over HTTP reads each file's footer and
  about one row group per vessel instead of the files. Each piece carries its
  `start_time`/`end_time` and `hours` since the start, for a time window.

- `activity.parquet` - vessels under way per hour (`hours` since 2023-06-01 00:00 UTC,
  `vessels`): 120 rows, the histogram behind the example's time slider.

Trajectories are split into legs where a vessel went silent for over an hour or jumped further
than it could have sailed (a bad GPS fix). They are built across the whole five days,
so a leg runs on past midnight, then simplified to ~20 m with coordinates trimmed to
~10 m.

Why by vessel and not by day: the example fetches up to ten vessels' trajectories at once. Split
by day, each vessel sits in five places, and the same ten cost 2.5 times the requests and
bytes. A day split only wins for a window of about a day.

Source: [Marine Cadastre AIS](https://coast.noaa.gov/htdata/CMSP/AISDataHandler/)
(NOAA / BOEM), public domain.

## Rebuilding

`build.py` downloads the five days (~340 MB zip each, kept in mapso's `data/large/` as
parquet) and rewrites `recent/`, `trajectories/` and the two small parquet files. It needs a
mapso checkout next to this repository (or `MAPSO_REPO=/path/to/mapso`) and runs in its
environment:

    uv run --project ../mapso python ais/build.py

Rebuild after a mapso change to the tile set format (`tileset.json`'s version) or to how
tiles are built. Keep every file under GitHub's 50 MB warning, and out of Git LFS
(raw.githubusercontent.com serves an LFS pointer, not the file).
