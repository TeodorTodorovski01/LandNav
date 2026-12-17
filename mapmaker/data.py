"""Data sources: an OpenStreetMap extract (.osm.pbf -> SQLite with R-tree) and Copernicus GLO-30 DEM tiles."""
import json
import math
import os
import sqlite3
import urllib.request

import numpy as np

from .geo import latin

KEYS = ('highway', 'building', 'landuse', 'natural', 'waterway', 'water', 'leisure', 'amenity', 'aerialway', 'power',
        'man_made', 'historic', 'tourism', 'place', 'railway', 'barrier', 'information')
# point features worth keeping (everything else with only shop/addr tags is dropped)
SKIP_POINT = {('highway', 'crossing'), ('highway', 'traffic_signals'), ('highway', 'street_lamp'), ('highway', 'stop'),
              ('highway', 'give_way'), ('highway', 'turning_circle'), ('highway', 'speed_camera'), ('highway', 'bus_stop')}
DROP_TAGS = ('addr:', 'source', 'note', 'fixme', 'created_by', 'check_date', 'opening_hours', 'phone', 'website',
             'contact:', 'payment:', 'email', 'wikimedia', 'image', 'mapillary')

GEOFABRIK = 'https://download.geofabrik.de/{region}-latest.osm.pbf'
COP_URL = ('https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_{ns}{lat:02d}_00_{ew}{lon:03d}_00_DEM/'
           'Copernicus_DSM_COG_10_{ns}{lat:02d}_00_{ew}{lon:03d}_00_DEM.tif')


def download(url, path, quiet=False):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    tmp = path + '.part'
    if not quiet:
        print('downloading', url)
    req = urllib.request.Request(url, headers={'User-Agent': 'landnav-mapmaker/1.0'})
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, 'wb') as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
    os.replace(tmp, path)
    return path


def refresh_osm(data_dir, have_date, region='europe/macedonia', log=print):
    """Fetch the newest Geofabrik extract if it is newer than `have_date` (YYYY-MM-DD) and rebuild osm.sqlite.
    Builds into a temp file and swaps it in, so a running app keeps reading the old DB until it reopens.
    Returns True if the DB was replaced."""
    import email.utils
    url = GEOFABRIK.format(region=region)
    req = urllib.request.Request(url, method='HEAD', headers={'User-Agent': 'landnav-mapmaker/1.0'})
    with urllib.request.urlopen(req, timeout=30) as r:
        remote = email.utils.parsedate_to_datetime(r.headers['Last-Modified']).date().isoformat()
    if have_date and remote <= have_date:
        log(f'OSM data is current ({have_date})'); return False
    pbf = os.path.join(data_dir, region.replace('/', '_') + '-latest.osm.pbf')
    if os.path.exists(pbf): os.remove(pbf)
    log(f'downloading OSM extract of {remote}'); download(url, pbf, quiet=True)
    tmp = os.path.join(data_dir, 'osm.new.sqlite')
    log('importing (Pi: ~15-30 min)'); build_osm_db(pbf, tmp)
    os.replace(tmp, os.path.join(data_dir, 'osm.sqlite'))
    return True


# ---------------------------------------------------------------------------------------------------------- OSM
def _clean(t):
    return {k: v for k, v in t.items() if not k.startswith(DROP_TAGS)}


def build_osm_db(pbf, db_path):
    """One-time import of a .osm.pbf into SQLite (+R-tree). North Macedonia takes ~2-4 minutes."""
    import osmium
    from shapely import wkb
    from shapely.geometry import mapping

    routes = {}

    class R(osmium.SimpleHandler):
        def relation(self, r):
            t = dict(r.tags)
            if t.get('type') == 'route' and t.get('route') in ('hiking', 'foot'):
                info = {k: t.get(k) for k in ('route', 'name', 'ref', 'osmc:symbol')}
                for m in r.members:
                    if m.type == 'w':
                        routes.setdefault(m.ref, []).append(info)

    R().apply_file(pbf)

    if os.path.exists(db_path):
        os.remove(db_path)
    con = sqlite3.connect(db_path)
    con.execute('CREATE TABLE feat (id INTEGER PRIMARY KEY, props TEXT, geom TEXT)')
    con.execute('CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy)')
    buf = []
    fab = osmium.geom.WKBFactory()

    def add(props, geom, bounds):
        buf.append((props, geom, bounds))
        if len(buf) >= 5000:
            flush()

    def flush():
        cur = con.cursor()
        for props, geom, (x0, y0, x1, y1) in buf:
            cur.execute('INSERT INTO feat (props, geom) VALUES (?, ?)', (json.dumps(props, ensure_ascii=False), json.dumps(geom)))
            cur.execute('INSERT INTO idx VALUES (?, ?, ?, ?, ?)', (cur.lastrowid, x0, x1, y0, y1))
        buf.clear()

    class H(osmium.SimpleHandler):
        def node(self, n):
            t = dict(n.tags)
            if not t or not (any(k in t for k in KEYS) or 'ele' in t):
                return
            if any((k, t.get(k)) in SKIP_POINT for k in t):
                return
            if not n.location.valid():
                return
            x, y = n.location.lon, n.location.lat
            add(_clean(t), {'type': 'Point', 'coordinates': [x, y]}, (x, y, x, y))

        def way(self, w):
            t = dict(w.tags)
            if not any(k in t for k in KEYS) and w.id not in routes:
                return
            try:
                pts = [(nd.lon, nd.lat) for nd in w.nodes]
            except Exception:
                return
            if len(pts) < 2:
                return
            closed = pts[0] == pts[-1] and len(pts) > 3
            area = closed and 'highway' not in t and (
                'building' in t or 'landuse' in t or 'leisure' in t or 'amenity' in t or 'water' in t or t.get('area') == 'yes'
                or ('natural' in t and t['natural'] not in ('tree_row', 'cliff', 'ridge', 'coastline', 'arete')))
            p = _clean(t)
            if w.id in routes:
                p['_routes'] = routes[w.id]
            xs = [a for a, _ in pts]; ys = [b for _, b in pts]
            geom = {'type': 'Polygon', 'coordinates': [pts]} if area else {'type': 'LineString', 'coordinates': pts}
            add(p, geom, (min(xs), min(ys), max(xs), max(ys)))

        def area(self, a):
            if a.from_way():
                return
            t = dict(a.tags)
            if not any(k in t for k in ('landuse', 'natural', 'leisure', 'building', 'water', 'amenity')):
                return
            try:
                g = wkb.loads(fab.create_multipolygon(a), hex=True)
            except Exception:
                return
            add(_clean(t), mapping(g), g.bounds)

    H().apply_file(pbf, locations=True)
    flush()
    hdr = osmium.io.Reader(pbf, osmium.osm.osm_entity_bits.NOTHING)
    stamp = hdr.header().get('osmosis_replication_timestamp') or hdr.header().get('timestamp') or ''
    hdr.close()
    con.execute('CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)')
    con.execute('INSERT INTO meta VALUES (?, ?)', ('timestamp', stamp))
    con.execute('INSERT INTO meta VALUES (?, ?)', ('source', os.path.basename(pbf)))
    con.commit()
    n = con.execute('SELECT COUNT(*) FROM feat').fetchone()[0]
    con.close()
    return n


class OsmDB:
    def __init__(self, path):
        if not os.path.exists(path):
            raise FileNotFoundError(f'{path} not found - run: python setup_data.py')
        self.con = sqlite3.connect(path, check_same_thread=False)
        row = self.con.execute("SELECT v FROM meta WHERE k='timestamp'").fetchone()
        self.timestamp = (row[0] if row else '')[:10]
        self._names = None          # search index, built on the first search (~35k named features)

    def query(self, w, s, e, n):
        rows = self.con.execute(
            'SELECT f.props, f.geom FROM idx JOIN feat f ON f.id = idx.id '
            'WHERE idx.maxx >= ? AND idx.minx <= ? AND idx.maxy >= ? AND idx.miny <= ?', (w, e, s, n))
        return [{'type': 'Feature', 'properties': json.loads(p), 'geometry': json.loads(g)} for p, g in rows]

    def search(self, q, limit=25):
        """Named places, peaks, huts, springs, water, trails and hiking routes. Latin or Cyrillic; case and accents
        ignored. Each hit: name, kind, lat, lon, bbox [w, s, e, n]."""
        if self._names is None:
            self._names = _name_index(self.con)
        k = _fold(q).strip()
        if len(k) < 2:
            return []
        hits = [h for h in self._names if k in h['key']]
        hits.sort(key=lambda h: (h['key'].split('|')[0] != k, not h['key'].startswith(k), KIND_ORDER.get(h['kind'], 9), h['name']))
        towns = [h for h in self._names if h['kind'] in ('city', 'town', 'village')]
        out = []
        for h in hits[:limit]:
            d2 = lambda t: (t['lat'] - h['lat']) ** 2 + ((t['lon'] - h['lon']) * 0.75) ** 2
            near = min((t for t in towns if t is not h), key=d2, default=None)
            out.append(dict({x: h[x] for x in ('name', 'kind', 'lat', 'lon', 'bbox', 'ele')}, latin=latin(h['name']),
                            near=near and latin(near['name']), near_km=near and round(math.sqrt(d2(near)) * 111, 1)))
        return out


KIND_ORDER = {'peak': 0, 'alpine hut': 1, 'hiking route': 2, 'city': 3, 'town': 3, 'village': 4, 'trail': 5}
TRAIL_HW = ('path', 'footway', 'track', 'bridleway', 'steps', 'cycleway')


def _fold(s):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFKD', latin(s or '').lower()) if not unicodedata.combining(c))


def _name_index(con):
    """One entry per name + kind; pieces of the same trail / river / route are merged into one bbox."""
    out = {}

    def add(name, kind, coords, en='', ele=None):
        xs, ys = [c[0] for c in coords], [c[1] for c in coords]
        h = out.get((name, kind))
        if h and (min(xs) > h['bbox'][2] + 0.05 or max(xs) < h['bbox'][0] - 0.05):    # same name far away: another one
            h = out.get((name, kind, round(xs[0], 1), round(ys[0], 1)))
            key = (name, kind, round(xs[0], 1), round(ys[0], 1))
        else:
            key = (name, kind)
        if not h:
            out[key] = dict(name=name, kind=kind, key=_fold(name) + '|' + _fold(en), bbox=[min(xs), min(ys), max(xs), max(ys)], ele=ele)
        else:
            b = h['bbox']; h['bbox'] = [min(b[0], min(xs)), min(b[1], min(ys)), max(b[2], max(xs)), max(b[3], max(ys))]

    for p, g in con.execute("SELECT props, geom FROM feat WHERE props LIKE '%name%' OR props LIKE '%_routes%'"):
        p, g = json.loads(p), json.loads(g)
        c = g['coordinates']
        while isinstance(c[0][0] if isinstance(c[0], list) else None, list):
            c = c[0]                                   # polygon / multipolygon: outer ring of the first part
        coords = c if isinstance(c[0], list) else [c]
        for r in p.get('_routes') or []:
            if r.get('name') or r.get('ref'):
                add(r.get('name') or r['ref'], 'hiking route', coords)
        nm = p.get('name')
        if not nm:
            continue
        hw = p.get('highway')
        kind = (p.get('place') or ('trail' if hw in TRAIL_HW else None) or
                (p['natural'] if p.get('natural') in ('peak', 'saddle', 'spring', 'cave_entrance', 'cliff', 'ridge', 'valley', 'water') else None) or
                (p['tourism'].replace('_', ' ') if p.get('tourism') in ('alpine_hut', 'wilderness_hut', 'viewpoint', 'camp_site', 'picnic_site') else None) or
                (p['waterway'] if p.get('waterway') in ('river', 'stream', 'canal') else None) or
                ('lake' if p.get('water') in ('lake', 'reservoir') else None) or
                (p['amenity'].replace('_', ' ') if p.get('amenity') in ('shelter', 'place_of_worship', 'drinking_water') else None) or
                (p['historic'] if p.get('historic') in ('ruins', 'monument', 'castle', 'archaeological_site') else None))
        if kind:
            add(nm, kind, coords, p.get('name:en', ''), p.get('ele'))
    for h in out.values():
        b = h['bbox']; h['lon'], h['lat'] = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return list(out.values())


# ---------------------------------------------------------------------------------------------------------- DEM
class Dem:
    """Copernicus GLO-30 tiles (1 x 1 degree GeoTIFFs, EPSG:4326). Missing tiles are downloaded on demand.
    Any other GeoTIFF in EPSG:4326 placed in the folder with the same naming also works."""

    def __init__(self, folder, auto_download=True, extra_files=()):
        self.folder = folder
        self.auto = auto_download
        self.extra = list(extra_files)
        os.makedirs(folder, exist_ok=True)

    def tile_path(self, lat, lon):
        ns, ew = ('N' if lat >= 0 else 'S'), ('E' if lon >= 0 else 'W')
        name = f'Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM.tif'
        return os.path.join(self.folder, name), COP_URL.format(ns=ns, lat=abs(lat), ew=ew, lon=abs(lon))

    def files_for(self, w, s, e, n):
        out = []
        for la in range(math.floor(s), math.floor(n) + 1):
            for lo in range(math.floor(w), math.floor(e) + 1):
                p, url = self.tile_path(la, lo)
                if not os.path.exists(p) and self.auto:
                    try:
                        download(url, p)
                    except Exception as ex:   # sea tiles do not exist
                        print('DEM tile not available:', url, ex)
                if os.path.exists(p):
                    out.append(p)
        return out + self.extra

    def sample(self, lon, lat, order=3):
        """Heights (m) at arrays of lon/lat."""
        import rasterio
        from rasterio.merge import merge
        from scipy.ndimage import map_coordinates
        w, e, s, n = lon.min() - 0.005, lon.max() + 0.005, lat.min() - 0.005, lat.max() + 0.005
        files = self.files_for(w, s, e, n)
        if not files:
            raise RuntimeError('no elevation data for this area')
        srcs = [rasterio.open(f) for f in files]
        try:
            arr, tr = merge(srcs, bounds=(w, s, e, n), nodata=-32767)
        finally:
            for x in srcs:
                x.close()
        a = arr[0].astype(np.float32)
        bad = a <= -1000
        if bad.any():
            a[bad] = np.nan
            from scipy.ndimage import distance_transform_edt
            idx = distance_transform_edt(np.isnan(a), return_distances=False, return_indices=True)
            a = a[tuple(idx)]
        col = (lon - tr.c) / tr.a - 0.5
        row = (lat - tr.f) / tr.e - 0.5
        return map_coordinates(a, [row, col], order=order, mode='nearest')
