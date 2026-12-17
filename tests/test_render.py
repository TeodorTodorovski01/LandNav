"""Checks for the map renderer.  Run:  python tests/test_render.py   (pytest also finds these)

The render test needs data/osm.sqlite and the DEM (python setup_data.py); without them it is skipped.
"""
import os
import re
import sys
import tempfile

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from mapmaker.render import layout, render, sheet_numbers, short_name  # noqa: E402
from mapmaker.tracks import read_track, semicircles  # noqa: E402
from mapmaker.trails import GRADE_BANDS, SAC, hike_time  # noqa: E402

LAT, LON = 41.9651, 21.3949          # Krstovar, Vodno
HAVE_DATA = os.path.exists(os.path.join(ROOT, 'data', 'osm.sqlite'))


def edge_mm(png, dpi=130):
    """Blank paper (mm) between the ink and each edge: left, right, top, bottom."""
    ink = np.asarray(Image.open(png).convert('L')) < 250
    ys, xs = np.where(ink); h, w = ink.shape
    return [v / dpi * 25.4 for v in (xs.min(), w - 1 - xs.max(), ys.min(), h - 1 - ys.max())]


def test_short_name():
    assert short_name('Vodno Krstovar West 2') == 'VKW2'
    assert short_name('Водно Крстовар Запад 3') == 'ВКЗ3'
    assert short_name('Exactly15chars!') == 'EXACTLY15CHARS!'       # 15 characters: kept as is
    assert short_name('  vodno  ') == 'VODNO'


GPX = b"""<?xml version="1.0"?>
<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Krstovar loop</name>
<trkseg><trkpt lat="41.9640" lon="21.3930"/><trkpt lat="41.9645" lon="21.3940"/><trkpt lat="41.9650" lon="21.3948"/></trkseg>
<trkseg><trkpt lat="41.9600" lon="21.3900"/><trkpt lat="41.9605" lon="21.3905"/></trkseg></trk></gpx>"""


def test_sheet_numbers():
    assert sheet_numbers([(0, 0), (1, 0), (0, -1), (1, -1)]) == [1, 2, 3, 4]          # 2 x 2
    assert sheet_numbers([(0, 0), (0, -1), (1, -1)]) == [1, 3, 4]                      # empty top-right keeps 2
    assert sheet_numbers([(-1, 0), (0, 0), (1, 0)]) == [1, 2, 3]


def test_read_gpx_gz_zip():
    import gzip, io, zipfile
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, 'w') as z:
        z.writestr('activity_123.gpx', GPX)
    for data, fname in ((GPX, 'a.gpx'), (gzip.compress(GPX), 'a.gpx.gz'), (zbuf.getvalue(), 'a.zip')):
        t = read_track(data, fname)
        assert t['name'] == 'Krstovar loop' and len(t['segs']) == 2, (fname, t)
        assert t['segs'][0][0] == [41.964, 21.393]
        assert 0.1 < t['km'] < 0.3, t['km']                 # the two segments only, not the gap between them
    assert semicircles(2 ** 31) == 180


def test_sun_times():
    import datetime as dt
    from mapmaker.weather import sun_times
    utc = [t.astimezone(dt.timezone.utc) for t in sun_times(41.9981, 21.4254, dt.date(2026, 12, 20))]
    assert [f'{t:%H:%M}' for t in utc[1:3]] in (['05:58', '15:05'], ['05:57', '15:05'], ['05:58', '15:04']), utc   # Open-Meteo: 06:58 / 16:05 CET


def test_hike_time_and_grades():
    assert abs(hike_time(8, 0, 0) - 2) < 1e-9                 # DIN 33466: 4 km/h on the flat
    assert abs(hike_time(4, 600, 0) - 2.5) < 1e-9             # 2 h up + half of 1 h flat
    assert hike_time(4, 0, 600) < hike_time(4, 600, 0)        # down is faster than up
    assert np.digitize([20 / 20 * 4, 12, 25, 40], GRADE_BANDS).tolist() == [0, 2, 4, 5]
    assert SAC['hiking'] == 1 and SAC['demanding_mountain_hiking'] == 3 and SAC['difficult_alpine_hiking'] == 6


def test_neighbour_sheets_line_up():
    for scale, orient in ((5000, 'landscape'), (10000, 'portrait'), (25000, 'landscape')):
        a = layout(LAT, LON, scale, 'A4', orient)
        ov = scale / 100                                            # 1 cm of paper
        east, south = layout(LAT, LON, scale, 'A4', orient, 1, 0), layout(LAT, LON, scale, 'A4', orient, 0, -1)
        assert east['E0'] - a['E0'] == (a['E1'] - a['E0']) - ov and east['N0'] == a['N0']
        assert a['N0'] - south['N0'] == (a['N1'] - a['N0']) - ov and south['E0'] == a['E0']


def test_render_series():
    if not HAVE_DATA:
        print('  skipped: no data (run python setup_data.py)')
        return
    from mapmaker.data import Dem, OsmDB
    osm, dem = OsmDB(os.path.join(ROOT, 'data', 'osm.sqlite')), Dem(os.path.join(ROOT, 'data', 'dem'))
    import datetime as dt
    from mapmaker import addons as AD, weather as W
    W.forecast = lambda lat, lon, ele: dict(fetched='test', hourly=dict(snow_depth=[0.12]), daily=dict(
        time=[f'2026-12-{d}' for d in range(18, 25)], weather_code=[3, 71, 0, 45, 61, 95, None],
        **{k: [1.5] * 7 for k in W.DAILY[1:]}))                # no network in tests
    W.snow = lambda bbox, size, end, days=5: (np.dstack([np.full(size[::-1] + (3,), 200, np.uint8),
                                                         (np.arange(size[0]) % 2 * 255).astype(np.uint8)[None, :].repeat(size[1], 0)]), end, end)
    W.relief = lambda bbox, size: None
    out = tempfile.mkdtemp()
    cases = [  # scale, orientation, mono, sheets, clipboard
        (10000, 'portrait', False, [(0, 0), (1, 0), (0, -1), (1, -1)], True),
        (25000, 'landscape', True, [(0, 0), (0, 1)], True),
        (5000, 'landscape', True, [(0, 0), (1, 0)], False),
    ]
    for scale, orient, mono, sheets, clipboard in cases:
        pdf = os.path.join(out, f'{scale}{orient}.pdf')
        info = render(LAT, LON, osm, dem, pdf, scale=scale, orientation=orient, title='Vodno Krstovar Test Sheet 7',
                      fields=True, fences=True, mono=mono, sheets=sheets, magnorth=True, steep=True, clipboard=clipboard, addons=AD.ADDONS if mono else (),  # every option: legend fits
                      tracks=[read_track(GPX, 'a.gpx')],
                      checkpoints=[(41.9640, 21.3930), (41.9660, 21.3990), (41.90, 21.30)])   # 3rd is off every sheet
        pages = len(re.findall(rb'/Type\s*/Page(?!s)', open(pdf, 'rb').read()))
        assert pages == info['pages'] and pages % 2 == 1, pages      # sheets keep even page counts, + route card
        assert info['trails_png'], 'the GPS track crosses sheet 1: it needs a trail page'
        assert info['trails_sac'], 'Vodno paths carry OSM sac_scale: some trail must show a SAC grade'
        assert len(info['pngs']) == len(sheets) and len(info['add_pngs']) == (2 if mono else 0)
        assert [c['n'] for c in info['checkpoints']] == [1, 2]
        for png in info['pngs'] + info['add_pngs'] + [info['back_png'], info['route_png'], info['trails_png']]:
            # closer than 6 mm and print dialogs shrink the page, which breaks the scale
            assert min(edge_mm(png)) >= 6, (png, edge_mm(png))
            if mono:
                rgb = np.asarray(Image.open(png).convert('RGB')).astype(int)
                assert np.abs(np.diff(rgb, axis=2)).max() <= 2, f'colour left in B&W: {png}'
        print(f'  1:{scale} {orient} {"B&W" if mono else "colour"} x{len(sheets)}{" clipboard" if clipboard else ""}: ok  ({out})')



def test_search():
    if not HAVE_DATA:
        print('  skipped: no data'); return
    from mapmaker.data import OsmDB
    osm = OsmDB(os.path.join(ROOT, 'data', 'osm.sqlite'))
    for q in ('kitka', 'Китка', 'KITKA'):                  # Latin, Cyrillic, any case
        h = osm.search(q)[0]
        assert h['latin'] == 'Kitka' and h['kind'] == 'peak', h
    assert osm.search('orasec')[0]['latin'] == 'Orašec'     # accents ignored
    assert osm.search('x') == []

def test_render_small_scale():
    """1:250k overview: renders, 10 km grid, no trail pages (trail info is for the hiking scales)."""
    if not HAVE_DATA:
        print('  skipped: no data'); return
    from mapmaker.data import Dem, OsmDB
    osm, dem = OsmDB(os.path.join(ROOT, 'data', 'osm.sqlite')), Dem(os.path.join(ROOT, 'data', 'dem'))
    pdf = os.path.join(tempfile.mkdtemp(), 'small.pdf')
    info = render(LAT, LON, osm, dem, pdf, scale=250000, title='Skopje overview', tracks=[read_track(GPX, 'a.gpx')])
    assert info['pages'] == 2 and not info['trails_png'], info['pages']
    for png in info['pngs'] + [info['back_png']]:
        assert min(edge_mm(png)) >= 6, (png, edge_mm(png))
    print('  1:250000 landscape x1: ok')

if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            print(name); fn()
    print('all passed')
