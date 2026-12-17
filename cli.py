"""Command-line map rendering.

    python cli.py --lat 41.9651 --lon 21.3949 --scale 10000 --orient portrait --title "Vodno Krstovar" -o krstovar.pdf
"""
import argparse
import os

from mapmaker.addons import ADDONS
from mapmaker.data import Dem, OsmDB
from mapmaker.render import render

HERE = os.path.dirname(os.path.abspath(__file__))

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--lat', type=float, required=True)
    ap.add_argument('--lon', type=float, required=True)
    ap.add_argument('--scale', type=int, default=25000)
    ap.add_argument('--paper', default='A4', choices=['A4', 'A3'])
    ap.add_argument('--orient', default='landscape', choices=['landscape', 'portrait'])
    ap.add_argument('--title')
    ap.add_argument('--canopy', type=float, default=5.0, help='metres to lower woods by (DEM sees tree tops); 0 = off')
    ap.add_argument('--fields', action='store_true', help='show open fields / meadows')
    ap.add_argument('--addons', default='', help='comma list of add-on pages: index,water,sun,slope,protractor,weather or all')
    ap.add_argument('--clipboard', action='store_true', help='trails on the back of each map, legend on the next sheet (flip-up printing)')
    ap.add_argument('--unnamed', action='store_true', help='trail pages for unnamed paths / tracks too')
    ap.add_argument('--no-landmarks', action='store_true', help='do not ring landmarks for compass bearings')
    ap.add_argument('--no-places', action='store_true', help='leave out town / village / district names')
    ap.add_argument('--steep', action='store_true', help='hatch slopes over 30 degrees')
    ap.add_argument('--fences', action='store_true', help='show fences and walls (1:30 000 and larger)')
    ap.add_argument('--mono', action='store_true', help='black & white print style')
    ap.add_argument('-o', '--out', default='map.pdf')
    a = ap.parse_args()
    osm = OsmDB(os.path.join(HERE, 'data', 'osm.sqlite'))
    dem = Dem(os.path.join(HERE, 'data', 'dem'))
    info = render(a.lat, a.lon, osm, dem, a.out, scale=a.scale, paper=a.paper, orientation=a.orient,
                  title=a.title, canopy=a.canopy, fields=a.fields, fences=a.fences, mono=a.mono, steep=a.steep, places=not a.no_places, unnamed=a.unnamed, clipboard=a.clipboard, addons=ADDONS if a.addons == 'all' else [x for x in a.addons.split(',') if x in ADDONS], landmarks=not a.no_landmarks)
    print(info)
