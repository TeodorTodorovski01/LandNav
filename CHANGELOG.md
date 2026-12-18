# Changelog

## 1.0.0 "Kale" (2026-12-19)

First production release. Runs on a PC or a Raspberry Pi (Pi 3B tested: 1:25 000 sheet in ~60 s).

**Maps**
- Printable vector PDF maps (A4 / A3) from OpenStreetMap + Copernicus GLO-30 DEM, scales 1:5 000 – 1:250 000.
- UTM / MGRS grid, 100 m edge ticks, lat/long ticks, north diagram (WMM2025 declination, grid ↔ magnetic in NATO mils).
- Contours, spot heights, hill shading, steep-slope hatching, tree-height correction.
- Landmark rings for compass bearings / resection; place names, fields, fences, B&W style, magnetic-north lines.

**Print-ready series**
- Multi-sheet series in one PDF, 1 cm overlap, sheet-layout diagram and overview map, padded for duplex.
- Back page: legend, grid-reference how-to, romer, PRINT CHECK line, walking-time ruler. Printed once per series.
- Clipboard mode: trails on the back of each map, legend on the next sheet (flip-up printing).

**Trails and routes**
- Trail pages: height profiles coloured by gradient, SAC T1–T6 strip, DIN 33466 times, 15-minute time strip, P1/P2 marks on the map.
- GPS tracks (GPX / FIT / .gz / .zip from Garmin Connect or Strava) on the map and as trail pages.
- Checkpoints (right-click), export to GPX, route card with grid refs, bearings in mils, distance, climb, time.

**Add-on pages**
- Field sheet: place index, water points, sun times for 7 days, slope gauge, mils protractor.
- Weather page: Open-Meteo ECMWF forecast + NASA VIIRS snow-cover map (prints an "unavailable" box when offline).

**Web app**
- Search peaks, huts, places, trails, springs (Latin or Cyrillic).
- Saved maps with Weather update and Map update (fresh OSM data, re-renders only when something changed).
- Raspberry Pi deploy: `landnav.service` user unit + `deploy.sh`.
