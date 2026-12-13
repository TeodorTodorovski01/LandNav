"""Read your own GPS tracks: GPX or FIT, also inside .gz or .zip (Garmin Connect "Export Original",
Strava "Export GPX" / account archive). Returns segments of [lat, lon] points, simplified for printing."""
import gzip
import io
import math
import os
import xml.etree.ElementTree as ET
import zipfile

from shapely.geometry import LineString

SEMI = 180 / 2 ** 31            # FIT stores positions in semicircles
GAP_M = 200                     # a jump longer than this between fixes starts a new segment (GPS gap, pause)


def semicircles(v):
    return v * SEMI


def _dist(a, b):
    """Metres between two (lat, lon) points (equirectangular: fine for steps of a few hundred metres)."""
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(b[0] - a[0], (b[1] - a[1]) * k) * 111_195


def _gpx(data):
    root = ET.fromstring(data)
    name = next((e.text for e in root.iter() if e.tag.endswith('name') and e.text), '')
    segs = []
    for parent, child in (('trkseg', 'trkpt'), ('rte', 'rtept')):       # GPX 1.0 and 1.1: match tags by suffix
        for seg in (e for e in root.iter() if e.tag.endswith(parent)):
            pts = [(float(p.get('lat')), float(p.get('lon'))) for p in seg if p.tag.endswith(child)]
            if pts: segs.append(pts)
    return name, segs


def _fit(data):
    import fitdecode
    pts, sport, start = [], '', None
    with fitdecode.FitReader(io.BytesIO(data)) as fit:
        for fr in fit:
            if fr.frame_type != fitdecode.FIT_FRAME_DATA:
                continue
            if fr.name == 'record':
                la = fr.get_value('position_lat', fallback=None); lo = fr.get_value('position_long', fallback=None)
                if la is not None and lo is not None:
                    pts.append((semicircles(la), semicircles(lo)))
                    start = start or fr.get_value('timestamp', fallback=None)
            elif fr.name == 'sport' and not sport:
                sport = str(fr.get_value('sport', fallback='') or '')
    if not pts:
        raise ValueError('this FIT file has no GPS positions (settings / monitoring file, or indoor activity)')
    return ' '.join(x for x in (sport.replace('_', ' ').capitalize(), f'{start:%Y-%m-%d}' if start else '') if x), [pts]


def _unpack(data, filename):
    """Bytes of the actual GPX/FIT file and its extension, unwrapping .gz and .zip."""
    if data[:2] == b'\x1f\x8b':
        data = gzip.decompress(data); filename = filename[:-3] if filename.lower().endswith('.gz') else filename
    if data[:4] == b'PK\x03\x04':
        z = zipfile.ZipFile(io.BytesIO(data))
        inner = next((n for n in z.namelist() if n.lower().endswith(('.fit', '.gpx'))), None)
        if not inner:
            raise ValueError('no .fit or .gpx file inside the zip')
        data, filename = z.read(inner), inner
    if data[8:12] == b'.FIT':
        return data, '.fit'
    if data.lstrip()[:1] == b'<':
        return data, '.gpx'
    raise ValueError(f'not a GPX or FIT file: {os.path.basename(filename)}')


def read_track(data, filename, tolerance=2e-5, max_points=20000):
    """-> dict(name, km, segs=[[[lat, lon], ...], ...])"""
    data, kind = _unpack(data, filename)
    name, segs = _gpx(data) if kind == '.gpx' else _fit(data)
    out, km = [], 0.0
    for seg in segs:            # split at GPS gaps so no straight line is drawn across them
        cur = [seg[0]]
        for a, b in zip(seg, seg[1:]):
            d = _dist(a, b)
            if d > GAP_M:
                out.append(cur); cur = [b]
            else:
                km += d / 1000; cur.append(b)
        out.append(cur)
    simple = []
    for seg in out:
        if len(seg) < 2: continue
        ls = LineString([(lo, la) for la, lo in seg]).simplify(tolerance)        # ~2 m: invisible at map scales
        simple.append([[round(la, 6), round(lo, 6)] for lo, la in ls.coords])
    if not simple:
        raise ValueError('track has no usable points')
    while sum(map(len, simple)) > max_points:       # rare: very long tracks; thin evenly
        thinner = [s[::2] if len(s) > 4 else s for s in simple]
        if sum(map(len, thinner)) == sum(map(len, simple)):
            raise ValueError('track too fragmented to print')
        simple = thinner
    base = os.path.basename(filename).split('.')[0]
    return dict(name=(name or base).strip()[:80], km=round(km, 2), segs=simple)
