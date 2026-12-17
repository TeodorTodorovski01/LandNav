# landnav-mapmaker

Make your own printable land-navigation / hiking maps (PDF, A4 or A3) from real data:

- **OpenStreetMap**: roads, trails (with names), woods, buildings, streams, springs, huts, churches, viewpoints, parking, marked hiking routes
- **Copernicus GLO-30 DEM** (30 m): contours, spot heights and hill shading
- **UTM / MGRS grid** with 1 km lines, 100 m edge ticks, lat/long ticks, a north diagram (declination from WMM2025 for today's date), a grid-reference example, legend and scale bar

You open a local web page, click the map to place the sheet centre, choose the scale and paper, and press **Generate PDF**.

## Example maps: Vodno and Matka, Skopje

Ready-to-print sets made with this pipeline are in [`examples/`](examples/):

| Set | Scale | Sheets | Covers |
|---|---|---|---|
| [Vodno hiking map](examples/vodno_hiking_1-10000_3_sheets.pdf) | 1:10 000, A4 portrait | 3 | Sv. Pantelejmon – Krstovar – Sredno Vodno – Markovi Kuli |
| [Vodno – Matka land nav](examples/vodno_matka_1-25000_2_sheets.pdf) | 1:25 000, A4 landscape | 2 | Matka canyon – Kale – Krstovar – Markovi Kuli |

**1:10 000, centre sheet: Krstovar and Sredno Vodno** (named trails, cable car, parking, springs, 100 m edge ticks)

![Vodno 1:10 000](examples/vodno_10k_krstovar.jpg)

**1:25 000, sheet 1: Matka canyon and Kale**

![Matka 1:25 000](examples/vodno_25k_matka.jpg)

**1:25 000, sheet 2: Krstovar and Sredno Vodno**

![Vodno 1:25 000](examples/vodno_25k_east.jpg)

These example sheets use OSM data from 2023-11-06. The north diagram shows declination for Dec 2026 (5°23′ E; grid ↔ magnetic 92 mils).
Generate fresh sheets with the app to get current data and today's declination.

## Install (Fedora)

```bash
sudo dnf install python3 python3-pip liberation-narrow-fonts   # narrow font for labels (optional)
cd landnav-mapmaker
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## One-time data setup

```bash
python setup_data.py                   # downloads North Macedonia from Geofabrik (~25 MB), builds data/osm.sqlite (~1 min)
```

The first time you render a map in a new area, the app downloads the elevation tile it needs
(about 30 MB per 1°×1° tile, from the public Copernicus DEM bucket on AWS) into `data/dem/`.

For fresher OpenStreetMap data later: `python setup_data.py --update`.
For another country: `python setup_data.py --region europe/serbia` (any Geofabrik path).

## Run the web app

```bash
python app.py
# open http://127.0.0.1:8000
```

1. Click the map (or drag the marker). The red rectangle shows exactly what the sheet will cover.
2. Choose the title, scale (1:5 000 – 1:50 000), paper (A4 / A3) and orientation.
3. Press **Generate PDF**. Sheets are saved in `output/`.

To build a multi-sheet set, place several sheets so that their rectangles slightly overlap.

## Command line

```bash
python cli.py --lat 41.9651 --lon 21.3949 --scale 10000 --orient portrait --title "Vodno Krstovar" -o krstovar.pdf
```

## Options

| Option | Meaning |
|---|---|
| scale | 1:10 000 for hiking detail, 1:25 000 standard military/land-nav, 1:50 000 overview |
| tree correction | Copernicus measures the tops of trees, not the ground; woods are lowered by this many metres (default 5, 0 = off) |
| contour interval | automatic: 10 m (index 50 m) up to 1:30 000, 20 m above that |
| add-on pages | place index, water points, sun times, slope gauge, mils protractor, weather (forecast + satellite snow map, needs internet). `--addons all` |
| clipboard mode | trails on the back of each map, legend on the next sheet (`--clipboard`). Print flip-up: long edge for landscape, short edge for portrait |

## Printing

Print at **100 % / Actual size**, never "Fit to page". Check that a 1 km grid square measures
100 mm at 1:10 000, 40 mm at 1:25 000, 20 mm at 1:50 000.

## Limits

- Accuracy is only as good as OSM and a 30 m DEM: contours are good to roughly ±5–10 m, and trails can change.
  Always verify on the ground.
- The heights printed next to named summits come from OpenStreetMap; spot heights come from the DEM.

## Data licences

- Map data © OpenStreetMap contributors, ODbL (https://www.openstreetmap.org/copyright)
- Copernicus DEM GLO-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA
- Web page basemaps: OpenTopoMap (CC-BY-SA) and OpenStreetMap tiles. They are only used for picking the area.
