# landnav-mapmaker

Make your own printable land-navigation / hiking maps (vector PDF, A4 or A3) from real data only:

- **OpenStreetMap**: roads, trails (with names), woods, buildings, streams, springs, huts, churches, viewpoints, parking, marked hiking routes, SAC difficulty
- **Copernicus GLO-30 DEM** (30 m): contours, spot heights, hill shading, steep-slope hatching, trail height profiles
- **UTM / MGRS grid** with 1 km lines, 100 m edge ticks, lat/long ticks, a north diagram (declination from WMM2025 for today's date, grid ↔ magnetic angle in NATO mils), a grid-reference how-to, legend, scale bar and romer

You open a local web page, search or click the map to place the sheets, tick what you want, and press **Generate PDF**.
It runs on a PC or on a Raspberry Pi, and the Pi keeps your saved maps.

## What a map contains

Every map is a **print-ready series**: one or more sheets in one PDF, laid out for double-sided printing.

| Page | What is on it |
|---|---|
| **Map front** | The map. Landmarks for compass bearings are ringed in purple. Trails with a profile are marked P1, P2… where they enter and leave the sheet. Checkpoints are numbered. A small sheet-layout diagram shows the neighbouring sheets. |
| **Back / legend** | Full name, legend, north diagram, grid-reference how-to (also converts 1:10k / 25k / 50k ruler readings), overview map of all sheets, printing notes, **romer** (1 km ruler at the sheet scale), **PRINT CHECK** line and a **walking-time ruler** (15 / 30 / 60 min on path and off-trail). Printed once per series, with sheet 1. |
| **Trail pages** | Height profile of each trail on the sheet (your GPS tracks, OSM marked routes, named paths), coloured by gradient, with an SAC T1–T6 strip, DIN 33466 walking times and a 15-minute time strip. |
| **Route card** | With 2 or more checkpoints: each leg's 8-figure grid ref, bearing (grid and magnetic, NATO mils), distance, climb and time. |
| **Add-on pages** | Field sheet (place index, water points, sun times for 7 days, slope gauge, mils protractor) and a weather page (forecast + satellite snow map). |

Pages are padded to an even count so front and back stay aligned in duplex printing.

### Feature pages (1:10 000 demo, Vodno Krstovar)

| Map front | Back / legend | Field sheet | Weather |
|---|---|---|---|
| ![Map front](examples/feature_front.jpg) | ![Back](examples/feature_back.jpg) | ![Field sheet](examples/feature_field.jpg) | ![Weather](examples/feature_weather.jpg) |

**Trail page**: gradient colours, SAC strip, where the trail is on this sheet / off the map, walking-time strip

![Trail page](examples/feature_trails.jpg)

**Route card** (from checkpoints)

![Route card](examples/feature_route.jpg)

## Example maps: Vodno and Matka, Skopje

Ready-to-print sets are in [`examples/`](examples/):

| Set | Scale | Sheets | Covers |
|---|---|---|---|
| [Vodno hiking map](examples/vodno_hiking_1-10000_3_sheets.pdf) | 1:10 000, A4 portrait | 3 | Sv. Pantelejmon – Krstovar – Sredno Vodno – Markovi Kuli |
| [Vodno – Matka land nav](examples/vodno_matka_1-25000_2_sheets.pdf) | 1:25 000, A4 landscape | 2 | Matka canyon – Kale – Krstovar – Markovi Kuli |

**1:10 000, centre sheet: Krstovar and Sredno Vodno**

![Vodno 1:10 000](examples/vodno_10k_krstovar.jpg)

**1:25 000, sheet 1: Matka canyon and Kale**

![Matka 1:25 000](examples/vodno_25k_matka.jpg)

**1:25 000, sheet 2: Krstovar and Sredno Vodno**

![Vodno 1:25 000](examples/vodno_25k_east.jpg)

The example PDFs use OSM data from 2023-11-06 and were made with an earlier version (no trail pages or add-ons).
The feature pages above were made in Dec 2026 with OSM data from 2026-12-16.
Generate fresh sheets with the app to get current data and today's declination.

## Install (Fedora)

```bash
sudo dnf install python3 python3-pip liberation-narrow-fonts   # narrow font for labels (optional)
cd LandNav
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## One-time data setup

```bash
python setup_data.py                   # downloads North Macedonia from Geofabrik (~25 MB), builds data/osm.sqlite (~1 min)
```

The first time you render a map in a new area, the app downloads the elevation tile it needs
(about 30 MB per 1°×1° tile, from the public Copernicus DEM bucket on AWS) into `data/dem/`.

For fresher OpenStreetMap data later: `python setup_data.py --update` (or **Map update** in the web app).
For another country: `python setup_data.py --region europe/serbia` (any Geofabrik path), or `--pbf file.osm.pbf` for a local file.

## Run the web app

```bash
python app.py
# opens http://127.0.0.1:8000
```

1. **Search** a peak, hut, village, trail or spring (Latin or Cyrillic, accents ignored), or click the map / drag the marker.
   The red rectangle shows exactly what the sheet will cover.
2. Choose the map name, scale (1:5 000 – 1:250 000), paper (A4 / A3), orientation and tree correction.
3. **Sheets**: add sheets with **+ West / + East / + North / + South**; click a sheet to select it, remove it with **Remove selected sheet**.
   Neighbouring sheets overlap by 1 cm.
4. **Checkpoints**: right-click the map to add one. **Checkpoints → GPX** saves them for your GPS. 2+ checkpoints add a route card.
5. **My tracks**: load GPX, FIT, `.gz` or `.zip` files (Garmin Connect / Strava exports). They are drawn on the map and get trail pages.
6. Tick the extras and add-on pages you want (see below) and press **Generate PDF**.

### Saved maps

Every map you generate is kept under **Saved maps** (in `maps/`, with its settings and tracks). For each one you can:

- **Weather update**: a fresh 1-page weather PDF for the same area, without reprinting the maps.
- **Map update**: downloads the newest OSM data, compares it with the saved map and re-renders only if something changed
  (it tells you the feature / trail counts before and after). If nothing changed you get "Map is up to date" and a weather PDF.
- **Delete** the map.

## Options

### Scales

| Scale | Use | Grid / contours |
|---|---|---|
| 1:5 000 | very fine detail, ~1.4 km per sheet | 100 m grid lines, 10 m contours, labelled index contours |
| 1:10 000 | hiking detail | 1 km grid, 10 m contours |
| 1:15 000 – 1:25 000 | 1:25 000 is the standard land-nav scale | 1 km grid, 10 m contours |
| 1:50 000 | overview | 1 km grid, 20 m contours |
| 1:100 000 | area overview, no trail pages | 2 km grid, 50 m contours |
| 1:250 000 | region overview, no trail pages, no minor roads or paths | 10 km grid, 100 m contours |

### Extras (web app tick boxes / command line)

| Option | CLI | Meaning |
|---|---|---|
| Tree correction | `--canopy 5` | Copernicus measures the tops of trees, not the ground; woods are lowered by this many metres (0 = off) |
| Fields | `--fields` | show open fields / meadows |
| Fences | `--fences` | show fences and walls (1:30 000 and larger) |
| Black & white | `--mono` | B&W print style, no colour |
| Magnetic north lines | (web app) | lines pointing to magnetic north across the map |
| Steep slopes | `--steep` | hatch slopes over 30° (on by default in the web app; up to 1:50 000) |
| Unnamed trails | `--unnamed` | trail pages also for unnamed paths / tracks (one per ≥ 1 km stretch between junctions) |
| Clipboard mode | `--clipboard` | trails on the back of each map, legend on the next sheet (see Printing) |
| Landmarks | `--no-landmarks` to turn off | purple rings on summits, hilltop churches, masts, towers, crosses and trig points that are far-visible, for resection |
| Place names | `--no-places` to turn off | town / village / district names |
| Add-on pages | `--addons index,water,sun,slope,protractor,weather` or `--addons all` | place index, water points, sun times, slope gauge, mils protractor, weather (needs internet; prints an "unavailable" box when offline) |

Contour interval is automatic: 10 m (index 50 m) up to 1:30 000, 20 m up to 1:50 000, then 50 m and 100 m.

### Data on the weather page

- Forecast: Open-Meteo, ECMWF IFS 0.25°, at the centre of the series.
- Snow cover: NASA GIBS VIIRS NOAA-20, the latest clear image of the last 5 days, over Blue Marble relief with towns and sheet frames.

## Command line

```bash
python cli.py --lat 41.9651 --lon 21.3949 --scale 10000 --orient portrait --title "Vodno Krstovar" \
              --steep --addons all -o krstovar.pdf
```

The command line makes one sheet. Use the web app for sheet series, checkpoints and GPS tracks.

## Printing

- Print at **100 % / Actual size**, never "Fit to page". Map ink stays ≥ 6 mm from the paper edge so the printer does not shrink it.
- Measure the **PRINT CHECK** line under the romer: it must have the length printed next to it. Or check a grid square:
  1 km = 100 mm at 1:10 000, 40 mm at 1:25 000, 20 mm at 1:50 000; at 1:5 000 a 100 m square = 20 mm.
- **Normal mode**: print double-sided (flip on long edge for portrait, short edge for landscape, as usual).
- **Clipboard mode**: print double-sided with the *other* flip edge (calendar style: long edge for landscape, short edge for portrait).
  Clip the stack at the top. Lift sheet 1 over the clip: its trail pages read upright above sheet 2's legend page,
  which is laid out bottom-up (legend, north diagram, romer at the bottom).

## Raspberry Pi

The app runs on a Pi as a small home server (tested on a Pi 3B: 1:25 000 ≈ 70 s, 1:250 000 ≈ 3.5 min, ~510 MB RAM).

- `landnav.service` is a user systemd unit that runs the app on `0.0.0.0:8000`
  (`LANDNAV_HOST` / `LANDNAV_PORT` env vars; default `127.0.0.1:8000` and opens the browser, for a local app).
- `./deploy.sh` copies the code and DEM tiles to the Pi with rsync and restarts the service.
  It does not copy `osm.sqlite`, `output/` or `maps/`: the Pi refreshes OSM data itself with **Map update** (needs `pip install osmium` there).

```bash
systemctl --user enable --now landnav     # on the Pi, once (with loginctl enable-linger)
./deploy.sh                               # from the PC, after each change
```

## Tests

```bash
.venv/bin/python tests/test_render.py     # ~2 min, needs data/ from setup_data.py
.venv/bin/python tests/test_app.py        # web API, saved maps, weather / map update (network faked)
```

See [`docs/TESTING.md`](docs/TESTING.md) for the paper tests and [`docs/PLAN.md`](docs/PLAN.md) for what is next.

## Limits

- Accuracy is only as good as OSM and a 30 m DEM: contours are good to roughly ±5–10 m, and trails can change.
  Always verify on the ground.
- The heights printed next to named summits come from OpenStreetMap; spot heights come from the DEM.
- Walking times (DIN 33466: 4 km/h, 300 m/h up, 500 m/h down) and the gradient bands are guides, not standards for your group.

## Data licences

- Map data © OpenStreetMap contributors, ODbL (https://www.openstreetmap.org/copyright)
- Copernicus DEM GLO-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA
- Weather: Open-Meteo (CC-BY 4.0), ECMWF IFS. Snow cover: NASA GIBS / VIIRS, Blue Marble (NASA)
- Web page basemaps: OpenTopoMap (CC-BY-SA) and OpenStreetMap tiles. They are only used for picking the area.
