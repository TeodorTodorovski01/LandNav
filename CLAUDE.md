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
  Contour interval is 10 m up to 1:30 000, otherwise 20 m. Each sheet is 2 PDF pages: front = map + one info row
  (short name, scale bar, GMA); back = full name, legend, north diagram, grid-ref how-to, credits. Front ink must stay
  >= 6 mm from the paper edge (else print dialogs "fit to page" and the scale breaks). `render(sheets=[(col,row)...])`
  makes a series in one PDF; neighbours overlap 1 cm; front shows a small sheet-layout diagram, back an overview map
  of all sheets (current one highlighted) and printing notes. Options: fields, fences, mono (B&W palette), checkpoints,
  magnorth (magnetic-north lines), steep (hatch slopes > 30°), tracks (user GPS tracks).
  Back page has a romer (1 km ruler at sheet scale, `_romer`) above the credits. Sheet numbers = matrix order over the series' bounding box
  (`sheet_numbers`). 2+ checkpoints add a last 'route card' page (legs in mils, climb).
  Trail pages: after each sheet's back, height profiles of the trails on it (your tracks, OSM marked routes, named
  paths >= 500 m on the sheet), filled by gradient band (GRADE_BANDS, own hiking bands, not a standard);
  line solid on this sheet, dotted on sheet N, dashed off map; each off-sheet stretch has boundary lines + a labelled
  <-> span. Profiles numbered per sheet; red dot = where the trail enters this sheet (or starts), violet = leaves
  (or ends), both numbered on the map front and marked on the profile (`_marks`, `_dot`; overlap strips count). Strip below: OSM sac_scale (SAC T1-T6),
  faint trail, steps (nearest tagged way within 15 m). Times: DIN 33466 (`hike_time`), also on route-card legs. Padded with a blank page
  to an even count so duplex printing stays aligned (`_trail_data` once per series, `_trail_page` per page).
- `mapmaker/trails.py`: trail pages (`_trail_data`, `_trail_page`, `_marks`, `_dot`), DIN 33466 `hike_time`, gradient
  bands, SAC map. Profile only if on the sheet: your track any length, marked route >= 200 m, named path >= 1 km.
- `mapmaker/data.py`: OSM import/query and DEM tile download/merge/sampling.
- `mapmaker/tracks.py`: read GPX / FIT (also .gz, .zip from Garmin Connect / Strava exports). Tracks live only in
  the browser and the render request; never stored on disk (personal location data).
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
- Real Geofabrik + Copernicus data downloaded and rendering checked (Krstovar grid ref verified with pyproj).
- Still untested: a double-sided paper print (1 km square = 100 mm at 1:10k, front/back alignment, dot and romer
  sizes) and a real Garmin Connect "Export Original" .zip / FIT file.
- Skipped: 5 m contours at 1:10k (30 m DEM can't support them).

## Run
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python setup_data.py
python app.py    # http://127.0.0.1:8000
python tests/test_render.py   # ~1 min; render part needs the data from setup_data.py
```
