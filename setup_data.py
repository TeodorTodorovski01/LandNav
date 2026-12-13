"""One-time data setup.

    python setup_data.py                       # North Macedonia (default)
    python setup_data.py --region europe/serbia
    python setup_data.py --update              # re-download the newest OSM extract

Downloads the OpenStreetMap extract from Geofabrik and builds data/osm.sqlite.
Elevation tiles (Copernicus GLO-30, ~30 MB each) are downloaded automatically
the first time you render a map in a new area, into data/dem/.
"""
import argparse
import os
import time

from mapmaker.data import GEOFABRIK, build_osm_db, download

HERE = os.path.dirname(os.path.abspath(__file__))

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--region', default='europe/macedonia', help='Geofabrik path, e.g. europe/macedonia, europe/greece')
    ap.add_argument('--pbf', help='use a local .osm.pbf instead of downloading')
    ap.add_argument('--update', action='store_true', help='download a fresh extract even if one exists')
    a = ap.parse_args()
    data = os.path.join(HERE, 'data')
    os.makedirs(data, exist_ok=True)
    pbf = a.pbf or os.path.join(data, a.region.replace('/', '_') + '-latest.osm.pbf')
    if not a.pbf:
        if a.update and os.path.exists(pbf):
            os.remove(pbf)
        download(GEOFABRIK.format(region=a.region), pbf)
    t = time.time()
    print('building data/osm.sqlite from', os.path.basename(pbf), '(a few minutes)...')
    n = build_osm_db(pbf, os.path.join(data, 'osm.sqlite'))
    print(f'done: {n} features in {time.time() - t:.0f} s')
