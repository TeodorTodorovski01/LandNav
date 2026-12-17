"""Add-on pages at the end of a series (before the route card): a field sheet (place index, water list, sun times,
slope gauge, mils protractor) and a conditions page (satellite snow map with a forecast table in its corner)."""
import datetime as dt
import math

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Circle, Rectangle

from . import weather as W
from .geo import latin

MM = 1 / 25.4
ADDONS = ('index', 'water', 'sun', 'slope', 'protractor', 'weather')
FIELD = ADDONS[:5]
INDEX_KINDS = {'place': 'place', 'peak': 'summit', 'hut': 'hut', 'church': 'church', 'mosque': 'mosque', 'ruin': 'ruin',
               'cave': 'cave', 'spring': 'spring', 'trig': 'trig point', 'cross': 'cross', 'watername': 'water'}


def _page(L):
    PW, PH = L['PW'], L['PH']
    fig = plt.figure(figsize=(PW * MM, PH * MM))
    A = fig.add_axes([0, 0, 1, 1]); A.set_axis_off(); A.set_xlim(0, PW); A.set_ylim(0, PH)
    return fig, A, PW, PH


def entries(points, label, G):
    """Index rows from one sheet's points (UTM): dicts with key, name, kind, ref (8-figure MGRS), sheets."""
    from .geo import mgrs
    out = []
    for p in points:
        kind, e, n, nm = p[0], p[1], p[2], p[3]
        if kind not in INDEX_KINDS and kind != 'water':
            continue
        lo, la = G.inv.transform(e, n)
        m = mgrs(la, lo, 5)
        out.append(dict(key=(kind, round(e, -2), round(n, -2), nm), kind=kind, name=nm, ele=p[4] if kind == 'peak' and len(p) > 4 else '',
                        ref=f'{m[3:5]} {m[5:9]} {m[10:14]}', sheets=[label]))
    return out


def merge(rows):
    """Same feature on two overlapping sheets: one row listing both sheets."""
    seen = {}
    for r in rows:
        if r['key'] in seen:
            seen[r['key']]['sheets'] += [s for s in r['sheets'] if s not in seen[r['key']]['sheets']]
        else:
            seen[r['key']] = dict(r, sheets=list(r['sheets']))
    return list(seen.values())


def field_page(L, title, scale, CI, rows, lat, lon, when, which, mono=False):
    fig, A, PW, PH = _page(L)
    X0, RW = 14, 92
    RX = PW - 14 - RW
    A.text(X0, PH - 12, f'FIELD SHEET  ·  {(title or "Map").strip().upper()}  ·  1 : {scale:,}'.replace(',', ' '),
           fontsize=11, fontweight='bold', va='top')

    # left: tables, flowing into as many sub-columns as fit
    cols = max(1, int((RX - 8 - X0 + 4) // 82))
    STEP, top, bot = 3.1, PH - 24, 14
    per_col = int((top - bot) // STEP)
    cells = []                                      # (kind, payload): 'h' heading, 'r' row, 'n' note

    def table(head, rs, note):
        if not rs: return
        cells.append(('h', head)); cells.append(('n', note))
        cells.extend(('r', r) for r in rs)
        cells.append(('n', ''))
    named = [r for r in rows if r['name'] and r['kind'] != 'water']
    if 'index' in which:
        order = list(INDEX_KINDS)
        table('PLACE INDEX', sorted(named, key=lambda r: (order.index(r['kind']), latin(r['name']))),
              'Named features from OpenStreetMap  ·  grid ref 8-figure (10 m)  ·  sheet')
    if 'water' in which:
        wat = sorted((r for r in rows if r['kind'] in ('spring', 'water')), key=lambda r: (r['kind'], latin(r['name'] or '~')))
        table('WATER POINTS', wat, 'OSM-tagged springs and taps: not checked as drinkable, may be dry')
    if len(cells) > cols * per_col:
        hidden = sum(1 for c in cells[cols * per_col - 1:] if c[0] == 'r')
        cells = cells[:cols * per_col - 1] + [('n', f'… and {hidden} more (zoom the map in for the rest)')]
    for i, (t, v) in enumerate(cells):
        x, y = X0 + (i // per_col) * 82, top - (i % per_col) * STEP
        if t == 'h': A.text(x, y, v, fontsize=7.5, fontweight='bold', va='center')
        elif t == 'n': A.text(x, y, v, fontsize=5.0, va='center', color='#555')
        else:
            nm = latin(v['name']) or ('spring' if v['kind'] == 'spring' else 'tap / drinking water')
            A.text(x, y, (nm[:30] + '…' if len(nm) > 31 else nm) + (f' {v["ele"]}' if v['ele'] else ''), fontsize=5.6, va='center')
            A.text(x + 46, y, INDEX_KINDS.get(v['kind'], 'tap'), fontsize=5.0, va='center', color='#555')
            A.text(x + 60, y, v['ref'], fontsize=5.6, va='center', family='monospace')
            A.text(x + 80, y, ','.join(str(s) for s in v['sheets']), fontsize=5.6, va='center', ha='right')

    # right column, top down: sun, slope gauge, protractor
    y = PH - 24
    if 'sun' in which:
        A.text(RX, y, 'SUN  (local time)', fontsize=7.5, fontweight='bold', va='center'); y -= 4.5
        A.text(RX, y, 'day          dawn    rise     set    dusk    daylight', fontsize=5.2, va='center', color='#555', family='monospace'); y -= 3.3
        for k in range(7):
            d = when + dt.timedelta(days=k)
            t = W.sun_times(lat, lon, d)
            f = lambda x: x.strftime('%H:%M') if x else '  -  '
            day = (t[2] - t[1]) if t[1] and t[2] else None
            A.text(RX, y, f'{d:%a %d %b}  {f(t[0])}   {f(t[1])}   {f(t[2])}   {f(t[3])}   '
                   + (f'{day.seconds // 3600}h{day.seconds % 3600 // 60:02d}' if day else ''), fontsize=5.6, va='center', family='monospace')
            y -= 3.3
        A.text(RX, y, 'Dawn / dusk: civil twilight (sun 6° below the horizon), enough light to walk.', fontsize=5.0, va='center', color='#555')
        y -= 9
    if 'slope' in which:
        A.text(RX, y, f'SLOPE GAUGE  (contours every {CI} m)', fontsize=7.5, fontweight='bold', va='center'); y -= 4
        A.text(RX, y, 'Match the gap between neighbouring contours; the closest pattern is the slope.', fontsize=5.0, va='center', color='#555'); y -= 4.5
        for ang in (5, 10, 15, 20, 25, 30, 35, 40, 45):
            d = CI * 1000 / scale / math.tan(math.radians(ang))        # mm between contours at this slope
            n = max(2, min(5, int((RW - 14) // d) + 1))
            A.text(RX, y, f'{ang}°', fontsize=5.6, va='center')
            for j in range(n):
                A.plot([RX + 9 + j * d] * 2, [y - 1.4, y + 1.4], color='black' if mono else '#8a5a2b', lw=0.5)
            A.text(RX + 9 + (n - 1) * d + 2, y, f'{d:.1f} mm', fontsize=4.6, va='center', color='#555')
            y -= 4
        y -= 5
    if 'protractor' in which:
        r = min(RW / 2 - 6, (y - 30) / 2)
        if r >= 18:
            cx, cy = RX + RW / 2, y - 6 - r
            A.text(RX, y, 'PROTRACTOR  (NATO mils, 6400 = 360°)', fontsize=7.5, fontweight='bold', va='center')
            A.add_patch(Circle((cx, cy), r, fc='none', ec='black', lw=0.5))
            for m in range(0, 6400, 20):
                a = math.radians(m * 360 / 6400)
                h = 3 if m % 400 == 0 else 2 if m % 100 == 0 else 1
                A.plot([cx + r * math.sin(a), cx + (r - h) * math.sin(a)], [cy + r * math.cos(a), cy + (r - h) * math.cos(a)], color='black', lw=0.3)
                if m % 400 == 0:
                    A.text(cx + (r + 2.2) * math.sin(a), cy + (r + 2.2) * math.cos(a), f'{m}', fontsize=4.6, ha='center', va='center')
            for deg in range(0, 360, 30):
                a = math.radians(deg)
                A.text(cx + (r - 6) * math.sin(a), cy + (r - 6) * math.cos(a), f'{deg}°', fontsize=4.2, ha='center', va='center', color='#555')
            A.plot([cx, cx], [cy - r, cy + r], color='black', lw=0.3); A.plot([cx - r, cx + r], [cy, cy], color='black', lw=0.3)
            A.text(RX, cy - r - 5, 'Centre on your point, N–S line on a grid line: read the grid bearing at the rim.\n'
                   'On paper it sits beside the map: cut it out or copy it onto clear film.', fontsize=5.0, va='top', color='#555', linespacing=1.4)
    A.text(X0, 8, 'Place and water data © OpenStreetMap contributors (ODbL).  Sun times computed (NOAA method, ±2 min).',
           fontsize=5.0, color='#555')
    return fig


def weather_page(L, title, frames_ll, labels, lat, lon, ele, osm, when, mono):
    """Main: snow map of the area around the series; top-right corner: 7-day forecast table."""
    fig, A, PW, PH = _page(L)
    X0 = 14
    A.text(X0, PH - 12, f'CONDITIONS  ·  {(title or "Map").strip().upper()}', fontsize=11, fontweight='bold', va='top')
    A.text(X0, PH - 18, f'Printed {dt.datetime.now():%Y-%m-%d %H:%M}.  Weather changes fast: check again on the day.',
           fontsize=6, va='top', color='#333')
    mx0, my0, mx1, my1 = X0 + 10, 24, PW - 14, PH - 24         # map box (mm); room left for the lat labels
    lats = [c[0] for f in frames_ll for c in f]; lons = [c[1] for f in frames_ll for c in f]
    k = math.cos(math.radians(lat))
    half_h = max(0.25, (max(lats) - min(lats)) * 1.2)            # degrees of latitude: at least ~28 km each way
    half_w = half_h * (mx1 - mx0) / (my1 - my0) / k
    cla, clo = (max(lats) + min(lats)) / 2, (max(lons) + min(lons)) / 2
    bbox = (clo - half_w, cla - half_h, clo + half_w, cla + half_h)
    px = (int((mx1 - mx0) * 4), int((my1 - my0) * 4))           # ~100 dpi is plenty for 375 m pixels
    ax = fig.add_axes([mx0 / PW, my0 / PH, (mx1 - mx0) / PW, (my1 - my0) / PH])
    ax.set_xlim(bbox[0], bbox[2]); ax.set_ylim(bbox[1], bbox[3]); ax.set_aspect(1 / k, adjustable='box')
    ext = (bbox[0], bbox[2], bbox[1], bbox[3])
    rel = W.relief(bbox, px)
    grey = lambda a: np.dot(a[..., :3] / 255, [0.299, 0.587, 0.114])
    if rel is not None:
        ax.imshow(grey(rel) * 0.35 + 0.62, extent=ext, cmap='gray', vmin=0, vmax=1, interpolation='bilinear')
    else:
        ax.set_facecolor('#eeeeee')
    sn = W.snow(bbox, px, when - dt.timedelta(days=1))
    if sn is not None:
        img = sn[0].astype(float) / 255
        if mono:
            g = np.where(img[..., 3] > 0, 0.25, 0)
            ax.imshow(np.dstack([np.full(g.shape, 0.3)] * 3 + [g * 2.4]), extent=ext, interpolation='nearest')
        else:
            ax.imshow(img, extent=ext, interpolation='nearest')
    for f, lab in zip(frames_ll, labels):
        xs, ys = [c[1] for c in f] + [f[0][1]], [c[0] for c in f] + [f[0][0]]
        ax.plot(xs, ys, color='black' if mono else '#c00000', lw=1.0)
        ax.text(sum(xs[:4]) / 4, sum(ys[:4]) / 4, str(lab), fontsize=8, fontweight='bold', ha='center', va='center',
                color='black' if mono else '#c00000')
    if osm is not None:
        from .data import _name_index
        if osm._names is None: osm._names = _name_index(osm.con)
        for h in osm._names:
            if h['kind'] in ('city', 'town') and bbox[0] < h['lon'] < bbox[2] and bbox[1] < h['lat'] < bbox[3]:
                ax.plot(h['lon'], h['lat'], 'o', ms=2.2, color='black')
                ax.text(h['lon'], h['lat'], ' ' + latin(h['name']), fontsize=5.5, va='center', clip_on=True)
    ax.set_aspect(1 / k, adjustable='box')                       # imshow reset it to 'equal'
    ax.tick_params(labelsize=5, length=2)
    ax.set_xticks(np.arange(math.ceil(bbox[0] * 10) / 10, bbox[2], 0.2)); ax.set_yticks(np.arange(math.ceil(bbox[1] * 10) / 10, bbox[3], 0.2))
    ax.set_xticklabels([f'{v:.1f}°E' for v in ax.get_xticks()]); ax.set_yticklabels([f'{v:.1f}°N' for v in ax.get_yticks()])

    # snow key, bottom-left inside the map
    key = ('SNOW SEEN BY SATELLITE: latest of ' + (f'{sn[1]:%d %b}–{sn[2]:%d %b}' if sn else 'the last 5 days') + '\n'
           + ('Shaded = snow (darker = more cover).' if mono else 'Yellow = thin, red = full snow cover.')
           + '  Blank = no snow seen, or cloud every day.' if sn else 'SNOW MAP UNAVAILABLE (offline or no satellite data).')
    ax.text(0.01, 0.015, key, transform=ax.transAxes, fontsize=5.4, va='bottom', linespacing=1.4,
            bbox=dict(fc='white', ec='#555', lw=0.4, pad=2.5))

    # forecast table, top-right corner of the map
    fc = W.forecast(lat, lon, ele)
    tw, rh = 112, 3.6
    rows = 9 if fc else 2
    tx, ty = mx1 - tw - 2, my1 - 2                              # top-left of the table box (mm, page coords)
    A = fig.add_axes([0, 0, 1, 1]); A.set_axis_off(); A.set_xlim(0, PW); A.set_ylim(0, PH)   # layer above the map
    A.add_patch(Rectangle((tx, ty - rows * rh - 4), tw, rows * rh + 4, fc='white', ec='#555', lw=0.4, zorder=5))
    T = lambda x, y, s, **kw: A.text(tx + 2 + x, y, s, fontsize=5.6, va='center', zorder=6, **kw)
    if not fc:
        T(0, ty - 3, 'FORECAST UNAVAILABLE (offline).', fontweight='bold')
        T(0, ty - 3 - rh, 'Check open-meteo.com or the national weather service before you go.')
    else:
        d = fc['daily']
        sd = (fc.get('hourly') or {}).get('snow_depth') or [None]
        T(0, ty - 3, f'FORECAST  {lat:.3f}°N {lon:.3f}°E at {ele:.0f} m  ·  model snow depth now: '
          + (f'{sd[0] * 100:.0f} cm' if sd[0] is not None else '?'), fontweight='bold')
        hdr = ('day', 'weather', 'max / min', 'rain', 'snow', 'wind / gust')
        xs = (0, 16, 46, 64, 77, 90)
        for x, h in zip(xs, hdr): T(x, ty - 3 - rh, h, color='#555')
        for i, day in enumerate(d['time'][:7]):
            y = ty - 3 - (i + 2) * rh
            v = lambda key: d[key][i]
            n = lambda key, f='{:.0f}': '-' if v(key) is None else f.format(v(key))
            T(xs[0], y, dt.date.fromisoformat(day).strftime('%a %d'))
            T(xs[1], y, W.WMO.get(v('weather_code'), '?'))
            T(xs[2], y, f"{n('temperature_2m_max')} / {n('temperature_2m_min')} °C")
            T(xs[3], y, n('precipitation_sum', '{:.1f}') + ' mm')
            T(xs[4], y, n('snowfall_sum', '{:.1f}') + ' cm')
            T(xs[5], y, f"{n('wind_speed_10m_max')} / {n('wind_gusts_10m_max')} km/h")
    A.text(X0, 8, ('Forecast: Open-Meteo.com (CC BY 4.0), ECMWF IFS 0.25° model' + (f', fetched {fc["fetched"]}' if fc else '')
                   + '; one ~25 km grid cell, mountain tops are colder and windier (~ −0.65 °C per 100 m up).\n'
                   'Snow: NASA EOSDIS GIBS, VIIRS NOAA-20 NDSI snow cover (~375 m).  Relief: NASA Blue Marble.  Towns © OpenStreetMap contributors.'),
           fontsize=5.0, color='#555', linespacing=1.4)
    return fig
