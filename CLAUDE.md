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
  Contour interval is 10 m up to 1:30 000, otherwise 20 m. At 1:7 500 and larger (`FINE`, i.e. the 1:5 000 option)
  the sheet covers only ~1.4 km, so thin 100 m grid lines + edge digits are added, each 50 m index contour is labelled every
  ~60 mm along its length, the grid-ref example and print check use 100 m squares (20 mm), and trail minimum lengths shrink with the scale. Frame size is rounded DOWN to 10 m. Legend page printed once per series (with sheet 1); sheets 2+ are map front + trails back ("legend on sheet 1"), padded even. Sheet 1 is 2 PDF pages: front = map + one info row
  (short name, scale bar, GMA); back = full name, legend, north diagram, grid-ref how-to (with a line to convert 1:10k/25k/50k ruler readings), credits. Front ink must stay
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
  (or ends), both labelled P1, P2… on the map front (P, not T: SAC grades are T1-T6; plain numbers = checkpoints) and marked on the profile (`_marks`, `_dot`; overlap strips count). Strip below: OSM sac_scale (SAC T1-T6),
  faint trail, steps (nearest tagged way within 15 m). Times: DIN 33466 (`hike_time`), also on route-card legs. Under each
  profile a time strip (`_time_strip`): cumulative DIN time along the trail, 15-min blocks, ticks at 30 min / 1 h.
  Romer has a bold PRINT CHECK line (ruler length in mm; the user's print shop once shrank to 97.5 %). Padded with a blank page
  to an even count so duplex printing stays aligned (`_trail_data` once per series, `_trail_page` per page).
- Small scales (`scale > SMALL` = 50 000, i.e. 1:100 000 and 1:250 000): overview maps. No trail pages / P dots, no
  buildings or service roads (1:250k: also no minor roads, tracks, paths), contours 50 m / 100 m, 10 km grid at 1:250k
  (grid-ref how-to gives a 6-figure ref), romer in km, 5' lat/long ticks at 1:250k.
- `mapmaker/trails.py`: trail pages (`_trail_data`, `_trail_page`, `_marks`, `_dot`), DIN 33466 `hike_time`, gradient
  bands, SAC map. Profile only if on the sheet: your track any length, marked route >= 200 m, named path >= 1 km (both × scale/10 000 below 1:10 000).
- `mapmaker/data.py`: OSM import/query and DEM tile download/merge/sampling.
- `mapmaker/tracks.py`: read GPX / FIT (also .gz, .zip from Garmin Connect / Strava exports). Tracks are stored in
  `maps/` with the saved map, on the user's own Pi.
- `mapmaker/geo.py`: projections, MGRS, declination, Macedonian Cyrillic→Latin transliteration.
- Search: `OsmDB.search()` (data.py) = in-memory index of named peaks/huts/places/trails/routes/water, Latin or Cyrillic,
  accents ignored, built at app start in a thread; `GET /api/search?q=`; box at top of the UI centres the sheet on a hit.
- `clipboard` option (UI tick box, `--clipboard`): for sheets with trail pages, PDF order becomes map, trails 1, back
  (legend page), trails 2 + credits, more trails. Same page count. Printed with the other flip edge (calendar style), so
  backs come out upside down: lift sheet 1 over the clip and see its trails above sheet 2's legend. Legend page is laid
  out bottom-up (legend, north diagram, romer low) since a half-lifted sheet shows the bottom first. Sheets with no trails
  keep the normal front/back.
- Walking-time ruler (`_timescale`, always on, under the romer): 15 / 30 / 60 min on path (4 km/h, DIN 33466) and
  off-trail (2.4 km/h, Tobler × 0.6) at the sheet scale; marks that don't fit drop off (5 / 10 min at 1:5k).
- Add-ons (`addons=`, UI tick boxes, `--addons a,b|all`; `mapmaker/addons.py`): pages after the last sheet, before the
  route card, padded even. Field sheet: place index + water list (OSM, 8-figure refs, sheet no.), sun times 7 days
  (offline NOAA calc, server time zone), slope gauge (contour gap per angle), mils protractor. Weather page
  (`mapmaker/weather.py`, needs network, fails soft to an 'unavailable' box): NASA GIBS VIIRS NOAA-20 snow cover,
  latest of the last 5 days, over Blue Marble relief + towns + sheet frames; forecast table in the top-right corner
  from Open-Meteo ECMWF IFS 0.25° at the series centre. Copernicus HR-S&I had no usable WMS (2026-12). Tests fake
  the network calls.
- `unnamed` option (UI tick box, `--unnamed`): trail pages also for unnamed paths/tracks, one per >= 1 km stretch between junctions (Kitka has no named/marked trails in OSM).
- 1:100k: 2 km grid (20 mm) + 1 km edge ticks, lighter hillshade/contours, no steep hatching above 1:50k.
- Landmarks (`landmarks`, default on, `--no-landmarks`): purple ring (mono: dashed black) on far-visible points for
  resection: summits / hilltop churches that are local tops, masts, towers, crosses, trig points (`man_made=survey_point`,
  new 'trig' symbol). Score = DEM rise over the land within 2 km (+ bonus for masts etc.), best 12, >= 15 mm apart.
- Place names on/off: `places` option (UI tick box, `--no-places`).
- `app.py`: FastAPI. `GET /api/footprint`, `POST /api/render`, serves `static/index.html` (Leaflet: click to place the sheet, red rectangle = exact footprint).
- `cli.py`: command-line render.
- `examples/`: Vodno sheets made in the chat (1:10 000 ×3 portrait, 1:25 000 ×2 landscape: Matka–Kale and Krstovar–Sredno Vodno).
  `examples/feature_*.jpg`: README pictures of each page type (1:10k Krstovar demo, Dec 2026).

## Decisions made so far
- 1:25 000 is the standard. 1:10 000 portrait is for the Vodno hikes (sheets West / Centre / East with 60 m overlap).
- Sheets have 100 m edge ticks, blue lat/long ticks, grid numbers repeated inside the frame, and marked hiking routes in red.
- Print at 100 % / actual size. Check that a 1 km square is 100 mm at 1:10k and 40 mm at 1:25k; at 1:5k a 100 m square is 20 mm.
- Checked against OSM summit heights: the DEM gives Krstovar 1062 vs 1066, Abedište 1040 vs 1044, Orašec 927 vs 941.

## Status / next steps
- Real Geofabrik + Copernicus data downloaded and rendering checked (Krstovar grid ref verified with pyproj).
- Still untested: a double-sided paper print (1 km square = 100 mm at 1:10k, front/back alignment, dot and romer
  sizes) and a real Garmin Connect "Export Original" .zip / FIT file.
- Skipped: 5 m contours at 1:10k (30 m DEM can't support them).

## Raspberry Pi (pivpn, Tailscale 100.93.124.48)
Copy in `~pivpn/LandNav` (own .venv, binary wheels, no osmium/pbf: data copied from the PC). `landnav.service`
runs it on 0.0.0.0:8000 (`LANDNAV_HOST` / `LANDNAV_PORT` env; default 127.0.0.1 + opens the browser = local app).
`./deploy.sh` = rsync + `systemctl --user restart landnav` (user unit + linger, no sudo). Pi 3B is slow: 1:25k ~70 s, 1:250k ~3.5 min, ~510 MB RAM.

## Run
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python setup_data.py
python app.py    # http://127.0.0.1:8000
python tests/test_render.py   # ~1 min; render part needs the data from setup_data.py
```
