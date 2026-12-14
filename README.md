# mapso example data

Data for [mapso](https://github.com/abrichardson00/mapso)'s examples that run in the
browser. The examples read it straight from this repository over HTTP
(`https://raw.githubusercontent.com/abrichardson00/mapso-example-data/main/...`):
raw.githubusercontent.com answers range requests, so a map fetches only the parts of a
file it needs, never the whole file.

| folder | example | what |
|---|---|---|
| [`ais/`](ais/) | [Vessel trajectories](https://abrichardson00.github.io/mapso/examples/vessels/marimo/) | five days of AIS vessel positions in US waters |

Each folder has a `build.py` that regenerates it from public sources, using mapso.
Files stay under GitHub's 50 MB warning and out of Git LFS (raw.githubusercontent.com
would serve an LFS pointer, not the file).
