"""
Build this folder's data - what mapso's Vessel tracks example
(examples/17_click_to_track.py) reads from this repository over HTTP. See README.md.

    uv run --project ../mapso python ais/build.py [out_dir]   # default: this folder

From one day of public AIS (mapso's examples/example_data.py: `ais`, `ais_tracks`,
downloaded and cached in mapso's data/large/ on first use) it writes:

- vessels/        a mapso tile set (Map.export_tiles): every vessel's LAST position of the
                  day, with its name, type, IMO, speed and distance sailed.
- tracks.parquet  every vessel's hourly track pieces (GeoParquet), sorted by MMSI in small
                  row groups, so `WHERE mmsi = ...` over HTTP fetches the footer and one
                  row group, not the file. Geometry is simplified to ~5 m and coordinates
                  trimmed to ~1 m, which keeps it well under GitHub's 50 MB warning.

Only those two are replaced; README.md and this script stay. Needs a mapso checkout next
to this repository, or MAPSO_REPO=/path/to/mapso. To try a build in the browser before
pushing it, mapso's scripts/check_vessel_tracks.py serves this folder to the exported page.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAPSO = Path(os.environ.get("MAPSO_REPO", HERE.parent.parent / "mapso")).resolve()
if not (MAPSO / "examples" / "example_data.py").exists():
    raise SystemExit(f"no mapso checkout at {MAPSO}: clone it next to this repository "
                     "or set MAPSO_REPO")
sys.path.insert(0, str(MAPSO / "examples"))
from example_data import dataset

TRACK_ROW_GROUP = 2048  # rows per row group: ~120 vessels' pieces each
SIMPLIFY_DEG = 0.00005  # ~5 m
PRECISION_DEG = 0.00001  # ~1 m


def vessels_sql(positions: str, tracks: str) -> str:
    """One row per vessel: its last position of the day and what it is."""
    return f"""
        WITH last AS (
            SELECT
                mmsi,
                arg_max(latitude, time) AS latitude,
                arg_max(longitude, time) AS longitude,
                max(time) AS last_seen,
                arg_max(speed_knots, time) AS speed_knots,
                arg_max(course, time) AS course,
                arg_max(nav_status, time) AS nav_status,
                any_value(vessel_name) AS vessel_name,
                nullif(any_value(imo), 'IMO0000000') AS imo,
                any_value(vessel_group) AS vessel_group,
                max(length_m) AS length_m,
                count(*) AS n_positions
            FROM read_parquet('{positions}')
            GROUP BY mmsi
        ), sailed AS (
            SELECT mmsi, round(sum(distance_km), 1) AS km_today
            FROM read_parquet('{tracks}') GROUP BY mmsi
        )
        SELECT
            last.*,
            coalesce(sailed.km_today, 0) AS km_today,
            coalesce(vessel_name, 'MMSI ' || mmsi) AS name,
            -- the map label: name, then type (and IMO, when it has one)
            coalesce(vessel_name, 'MMSI ' || mmsi) || chr(10) || vessel_group
                || coalesce(' · ' || imo, '') AS label
        FROM last LEFT JOIN sailed USING (mmsi)
    """


def tracks_sql(tracks: str) -> str:
    return f"""
        SELECT
            mmsi,
            CAST(hour(time) AS INTEGER) AS hour,
            start_time,
            end_time,
            n_positions,
            round(mean_speed_knots, 1) AS mean_speed_knots,
            round(max_speed_knots, 1) AS max_speed_knots,
            round(distance_km, 2) AS distance_km,
            ST_ReducePrecision(ST_SimplifyPreserveTopology(geometry, {SIMPLIFY_DEG}),
                               {PRECISION_DEG}) AS geometry
        FROM read_parquet('{tracks}')
        ORDER BY mmsi, start_time
    """


def build(out: Path) -> Path:
    from mapso.map import Map

    positions, tracks = dataset("ais"), dataset("ais_tracks")
    out.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out / "vessels", ignore_errors=True)
    (out / "tracks.parquet").unlink(missing_ok=True)

    builder = Map()
    builder.add_data("vessels", vessels_sql(positions, tracks))
    builder.export_tiles("vessels", out / "vessels")

    builder.duckdb_con.execute(f"""
        COPY ({tracks_sql(tracks)}) TO '{out / "tracks.parquet"}'
        (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE {TRACK_ROW_GROUP})
    """)

    for f in [*sorted((out / "vessels").iterdir()), out / "tracks.parquet"]:
        print(f"{f.relative_to(out)}: {f.stat().st_size / 1e6:.1f} MB")
    return out


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
