# CLAUDE.md: context for Claude Code

This project was started in a claude.ai chat. This file carries that context over.

## Owner
Teodor (GitHub: TeodorTodorovski01), a FEIT Skopje student. Uses it for hiking and land navigation on **Vodno / Matka (Skopje, North Macedonia)**.
He wants short, direct answers and writes informally.

## What the project does
Makes printable military-style land-nav / hiking maps (vector PDF, A4/A3) from real data only, with no invented features:
- **OpenStreetMap**: Geofabrik extract → `setup_data.py` → `data/osm.sqlite` (SQLite + R-tree). Includes hiking route relations (`_routes`) and trail names.
- **Copernicus GLO-30 DEM**: 1°×1° COG tiles auto-downloaded from `copernicus-dem-30m.s3.amazonaws.com` into `data/dem/`. This is a surface model, so woods are lowered by `canopy` metres (default 5).
- **UTM grid** (zone auto, WGS84), MGRS grid-reference example, magnetic declination from WMM2025 (`pygeomag`) for today's date, grid convergence, GMA in NATO mils (6400).

## Layout
- `mapmaker/render.py`: `layout()` computes the sheet frame (UTM, centred on lat/lon). `render()` draws the whole sheet (matplotlib → PDF + PNG).
  Symbol offsets are written in metres at 1:25 000 and scaled by `K = scale/25000`. Paper margins: `SIDE, BAND, TOP`.
  Contour interval is 10 m up to 1:30 000, otherwise 20 m. The legend, north diagram and grid ref sit in the bottom band (46 mm).
- `mapmaker/data.py`: OSM import/query and DEM tile download/merge/sampling.
- `mapmaker/geo.py`: projections, MGRS, declination, Macedonian Cyrillic→Latin transliteration.
- `app.py`: FastAPI. `GET /api/footprint`, `POST /api/render`, serves `static/index.html` (Leaflet: click to place the sheet, red rectangle = exact footprint).
- `cli.py`: command-line render.
- `examples/`: Vodno sheets made in the chat (1:10 000 ×3 portrait, 1:25 000 ×2 landscape: Matka–Kale and Krstovar–Sredno Vodno).

## Decisions made so far
- 1:25 000 is the standard. 1:10 000 portrait is for the Vodno hikes (sheets West / Centre / East with 60 m overlap).
- Sheets have 100 m edge ticks, blue lat/long ticks, grid numbers repeated inside the frame, and marked hiking routes in red.
- Print at 100 % / actual size. Check that a 1 km square is 100 mm at 1:10k and 40 mm at 1:25k.
- Checked against OSM summit heights: the DEM gives Krstovar 1062 vs 1066, Abedište 1040 vs 1044, Orašec 927 vs 941.

## Status / next steps
- Not yet tested against real downloads from Geofabrik / AWS. The chat environment had no internet, so it was tested with a stand-in DEM.
  First job: `python setup_data.py`, then render a Vodno sheet and check it.
- Ideas: multi-sheet series button in the UI, magnetic-north lines option, 5 m contours at 1:10k, GPX track overlay.

## Run
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python setup_data.py
python app.py    # http://127.0.0.1:8000
```
