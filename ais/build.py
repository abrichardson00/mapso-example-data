"""
Build this folder's data - what mapso's Vessel trajectories example
(examples/17_vessel_trajectories.py) reads from this repository over HTTP. See README.md.

    uv run --project ../mapso python ais/build.py [out_dir]   # default: this folder

From five days of public AIS (mapso's examples/example_data.py downloads each day, ~340 MB
zipped, and caches the positions in mapso's data/large/ais/) it writes:

- recent/    a mapso tile set (Map.export_tiles): every vessel's trajectory over the LAST
             2 HOURS (the map's base layer), in 5-minute pieces with their `minutes`
             and `vessel_group` (both tile dimensions: the map fades by one and
             filters by the other).
- vessels.parquet  one row per vessel - its last position, name, type, IMO, speed and
             distance sailed - sorted by MMSI in small row groups, so the vessels a
             selection names cost a row group each.
- activity.parquet vessels broadcasting per hour (the time histogram's bars).
- trajectories/  every vessel's trajectory in hourly pieces (GeoParquet), built across
             the whole window (a leg runs on past midnight), split BY VESSEL into five files of
             consecutive MMSI ranges (trajectories_0.parquet ... trajectories_4.parquet, ~15 MB
             each), sorted by MMSI in small row groups. So a vessel's five days are
             contiguous: `WHERE mmsi IN (...)` over HTTP fetches each file's footer and one
             row group per vessel. (Split by day instead, the same ten vessels cost 2.5x
             the requests and bytes, since each vessel then sits in five places; a day
             split only wins for a window of about one day.) Geometry is simplified to
             ~20 m and snapped to a ~10 m grid.

Only those are replaced; README.md and this script stay. Needs a mapso checkout next
to this repository, or MAPSO_REPO=/path/to/mapso. To try a build in the browser before
pushing it, mapso's scripts/check_vessel_trajectories.py serves this folder to the exported page.
"""

from __future__ import annotations

import os
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAPSO = Path(os.environ.get("MAPSO_REPO", HERE.parent.parent / "mapso")).resolve()
if not (MAPSO / "examples" / "example_data.py").exists():
    raise SystemExit(f"no mapso checkout at {MAPSO}: clone it next to this repository "
                     "or set MAPSO_REPO")
sys.path.insert(0, str(MAPSO / "examples"))
from example_data import LARGE_DIR, ais_positions, ais_tracks_sql

FIRST_DAY, N_DAYS = date(2023, 6, 1), 5
DAYS = [(FIRST_DAY + timedelta(days=i)).isoformat() for i in range(N_DAYS)]
TRAJECTORY_CHUNKS = 16  # the raw trajectories are built this many groups of vessels at a time
TRAJECTORY_FILES = 5  # trajectories are split by MMSI range into this many files (~15 MB each)
TRAJECTORY_ROW_GROUP = 2048  # rows per row group: ~120 vessels' pieces each
RECENT_HOURS = 2  # the base layer: every vessel's last this-many hours ...
RECENT_PIECE_MINUTES = 5  # ... in pieces this long (the steps of its fade)
SIMPLIFY_DEG = 0.0002  # ~20 m
PRECISION_DEG = 0.0001  # ~10 m


def vessels_sql(positions: str, trajectories: str) -> str:
    """One row per vessel: its last position in the window and what it is."""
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
                arg_max(vessel_name, time) AS vessel_name,
                nullif(arg_max(imo, time), 'IMO0000000') AS imo,
                arg_max(vessel_group, time) AS vessel_group,
                max(length_m) AS length_m,
                count(*) AS n_positions
            FROM {positions}
            GROUP BY mmsi
        ), sailed AS (
            SELECT mmsi, round(sum(distance_km), 1) AS km_sailed
            FROM {trajectories} GROUP BY mmsi
        )
        SELECT
            last.*,
            coalesce(sailed.km_sailed, 0) AS km_sailed,
            coalesce(vessel_name, 'MMSI ' || mmsi) AS name,
            -- the map label: name, then type (and IMO, when it has one)
            coalesce(vessel_name, 'MMSI ' || mmsi) || chr(10) || vessel_group
                || coalesce(' · ' || imo, '') AS label
        FROM last LEFT JOIN sailed USING (mmsi)
    """


def trajectories_sql(trajectories: str, labels: str) -> str:
    """The published pieces: lean columns, simplified geometry, the end point (so a label
    can sit at the end of a time window's trajectory without the spatial extension), the
    vessel's label, and `hours` since the window's start (for a colour ramp)."""
    return f"""
        SELECT
            t.mmsi,
            t.time,
            CAST(epoch(t.time - TIMESTAMP '{DAYS[0]}') / 3600 AS INTEGER) AS hours,
            t.start_time,
            t.end_time,
            round(t.mean_speed_knots, 1) AS mean_speed_knots,
            round(t.distance_km, 2) AS distance_km,
            round(ST_X(ST_EndPoint(t.geometry)), 5) AS end_lon,
            round(ST_Y(ST_EndPoint(t.geometry)), 5) AS end_lat,
            l.label,
            ST_ReducePrecision(ST_SimplifyPreserveTopology(t.geometry, {SIMPLIFY_DEG}),
                               {PRECISION_DEG}) AS geometry
        FROM {trajectories} t JOIN {labels} l USING (mmsi)
    """


def build(out: Path) -> Path:
    from mapso.map import Map
    from mapso.map.helpers import ensure_spatial

    positions = "read_parquet([" + ", ".join(f"'{p}'" for p in ais_positions(DAYS)) + "])"
    builder = Map()
    con = ensure_spatial(builder.duckdb_con)  # (the trajectory SQL is ST_* throughout)

    # trajectories across the whole window, cached next to the positions. Built in chunks of
    # vessels (a vessel's trajectory depends only on its own positions): in one query the
    # per-piece point lists of 44M positions exhaust memory - they can't spill
    raw_dir = LARGE_DIR / "ais" / f"trajectories_{DAYS[0]}_{DAYS[-1]}"
    if not (raw_dir / "done").exists():
        shutil.rmtree(raw_dir, ignore_errors=True)
        raw_dir.mkdir(parents=True)
        for k in range(TRAJECTORY_CHUNKS):
            print(f"building trajectories for {DAYS[0]} .. {DAYS[-1]}: "
                  f"chunk {k + 1}/{TRAJECTORY_CHUNKS}", flush=True)
            chunk = f"(SELECT * FROM {positions} WHERE mmsi % {TRAJECTORY_CHUNKS} = {k})"
            con.execute(f"COPY ({ais_tracks_sql(chunk)}) TO '{raw_dir / f'part_{k}.parquet'}' "
                        "(FORMAT parquet, COMPRESSION zstd)")
        (raw_dir / "done").touch()
    trajectories = f"read_parquet('{raw_dir}/part_*.parquet')"

    out.mkdir(parents=True, exist_ok=True)
    # (vessels/: an earlier points tile set; tracks/: the trajectories' earlier name)
    for old in ("vessels", "recent", "trajectories", "tracks"):
        shutil.rmtree(out / old, ignore_errors=True)
    (out / "trajectories.parquet").unlink(missing_ok=True)  # the one-day layout

    con.execute(f"CREATE TEMP TABLE vessels AS {vessels_sql(positions, trajectories)}")
    con.execute(f"""
        COPY (SELECT mmsi, name, label, vessel_group, imo, length_m, last_seen,
                     speed_knots, nav_status, km_sailed, longitude, latitude
              FROM vessels ORDER BY mmsi)
        TO '{out / "vessels.parquet"}'
        (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE {TRAJECTORY_ROW_GROUP})
    """)
    con.execute("CREATE TEMP TABLE labels AS SELECT mmsi, label, vessel_group FROM vessels")
    con.execute(f"CREATE TEMP TABLE pieces AS {trajectories_sql(trajectories, 'labels')}")

    # the base layer: every vessel's trajectory over the last RECENT_HOURS, cut into
    # RECENT_PIECE_MINUTES pieces straight from the positions (the hourly pieces above made
    # a 12-step fade, and over 12 hours a vessel's silences left many trajectories starting
    # mid-fade). `minutes` (since the window's start; 24 values, so a dimension: tiles keep
    # each step's pieces apart) lets the map fade and thin a trajectory back in time.
    # `vessel_group` (10 values) is a second dimension, so the map can filter by vessel type
    # exactly at every zoom - at the cost of larger coarse tiles
    window_start = datetime.fromisoformat(DAYS[-1]) + timedelta(hours=24 - RECENT_HOURS)
    recent_positions = f"(SELECT * FROM {positions} WHERE time >= TIMESTAMP '{window_start}')"
    builder.add_data("recent", f"""
        SELECT t.mmsi, l.label, l.vessel_group, round(t.mean_speed_knots, 1) AS mean_speed_knots,
               round(t.distance_km, 2) AS distance_km,
               CAST(epoch(t.time - TIMESTAMP '{window_start}') / 60 AS INTEGER) AS minutes,
               ST_ReducePrecision(ST_SimplifyPreserveTopology(t.geometry, {SIMPLIFY_DEG}),
                                  {PRECISION_DEG}) AS geometry
        FROM ({ais_tracks_sql(recent_positions, f"{RECENT_PIECE_MINUTES} minutes")}) t
        JOIN labels l USING (mmsi)
        WHERE ST_GeometryType(t.geometry) <> 'POINT'
    """, override_big_data_warning=True)
    builder.export_tiles("recent", out / "recent")
    # each vessel to one of TRAJECTORY_FILES files by MMSI range, cut where the running row
    # count crosses an equal share - whole vessels, so a vessel's days are contiguous
    con.execute(f"""
        CREATE TEMP TABLE file_of AS
        SELECT mmsi, least(CAST(floor((sum(n) OVER (ORDER BY mmsi) - n)
                                      / sum(n) OVER () * {TRAJECTORY_FILES}) AS INTEGER),
                           {TRAJECTORY_FILES - 1}) AS file
        FROM (SELECT mmsi, count(*) AS n FROM pieces GROUP BY mmsi)
    """)
    (out / "trajectories").mkdir(parents=True)
    for k in range(TRAJECTORY_FILES):
        con.execute(f"""
            COPY (SELECT p.* FROM pieces p JOIN file_of USING (mmsi) WHERE file = {k}
                  ORDER BY mmsi, start_time)
            TO '{out / "trajectories" / f"trajectories_{k}.parquet"}'
            (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE {TRAJECTORY_ROW_GROUP})
        """)

    # vessels under way per hour (a vessel with a trajectory piece in it): 120 rows, the time
    # slider's histogram - computing it in the browser would read a column out of every
    # row group of the trajectory files
    con.execute(f"""
        COPY (SELECT hours, count(DISTINCT mmsi) AS vessels FROM pieces
              WHERE hours BETWEEN 0 AND {24 * N_DAYS - 1} GROUP BY hours ORDER BY hours)
        TO '{out / "activity.parquet"}' (FORMAT parquet)
    """)

    for f in sorted([*(out / "recent").iterdir(), *(out / "trajectories").rglob("*.parquet"),
                     out / "vessels.parquet", out / "activity.parquet"]):
        print(f"{f.relative_to(out)}: {f.stat().st_size / 1e6:.1f} MB")
    return out


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
