"""Projection helpers, MGRS, magnetic declination, Macedonian transliteration."""
import datetime as dt
import math
import os

from pyproj import Proj, Transformer

WGS84 = 4326


def utm_epsg(lat, lon):
    zone = int((lon + 180) // 6) + 1
    return (32600 if lat >= 0 else 32700) + zone, zone


class Grid:
    """UTM projection for one map sheet."""

    def __init__(self, lat, lon):
        self.epsg, self.zone = utm_epsg(lat, lon)
        self.fwd = Transformer.from_crs(WGS84, self.epsg, always_xy=True)   # lon,lat -> E,N
        self.inv = Transformer.from_crs(self.epsg, WGS84, always_xy=True)   # E,N -> lon,lat
        self.proj = Proj(self.epsg)

    def convergence(self, lat, lon):
        """Degrees; positive = grid north east of true north."""
        e, n = self.fwd.transform(lon, lat)
        e2, n2 = self.fwd.transform(lon, lat + 0.01)
        return -math.degrees(math.atan2(e2 - e, n2 - n))


def mgrs(lat, lon, precision=5):
    import mgrs as _m
    return _m.MGRS().toMGRS(lat, lon, MGRSPrecision=precision)


def declination(lat, lon, alt_km=0.5, when=None):
    """Magnetic declination (deg, east positive) and annual change from the World Magnetic Model 2025."""
    from pygeomag import GeoMag
    import pygeomag
    cof = os.path.join(os.path.dirname(pygeomag.__file__), 'wmm', 'WMM_2025.COF')
    g = GeoMag(coefficients_file=cof) if os.path.exists(cof) else GeoMag()
    when = when or dt.date.today()
    y = when.year + (when.timetuple().tm_yday - 0.5) / 365.25
    d0 = g.calculate(glat=lat, glon=lon, alt=alt_km, time=y).d
    d1 = g.calculate(glat=lat, glon=lon, alt=alt_km, time=y + 1).d
    return d0, d1 - d0, y


def deg_min(v):
    s = '-' if v < 0 else ''
    v = abs(v); d = int(v); m = int(round((v - d) * 60))
    if m == 60: d, m = d + 1, 0
    return f"{s}{d}°{m:02d}'"


def mils(deg):
    return deg * 6400 / 360


_TR = dict(zip('абвгдѓежзѕијклљмнњопрстќуфхцчџш',
               ['a', 'b', 'v', 'g', 'd', 'gj', 'e', 'ž', 'z', 'dz', 'i', 'j', 'k', 'l', 'lj', 'm', 'n', 'nj',
                'o', 'p', 'r', 's', 't', 'kj', 'u', 'f', 'h', 'c', 'č', 'dž', 'š']))
_TR.update({'ё': 'e', 'й': 'j', 'ы': 'y', 'э': 'e', 'ю': 'ju', 'я': 'ja', 'щ': 'šč', 'ъ': '', 'ь': '', 'ћ': 'ć', 'ђ': 'đ'})


def latin(s):
    """Macedonian (and most Serbian/Bulgarian) Cyrillic -> Latin."""
    out = []
    for ch in s or '':
        lo = ch.lower()
        if lo in _TR:
            r = _TR[lo]
            out.append(r.capitalize() if ch != lo else r)
        else:
            out.append(ch)
    return ''.join(out).replace('„', '"').replace('“', '"').replace('”', '"')
