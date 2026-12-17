"""Online data for the add-on pages: ECMWF forecast (Open-Meteo), satellite snow cover and relief (NASA GIBS), plus
offline sun times. Every fetch returns None on any failure: the map must print without network."""
import datetime as dt
import io
import json
import math
import urllib.parse
import urllib.request

import numpy as np

UA = {'User-Agent': 'LandNav-mapmaker/1.0'}
GIBS = 'https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi'
SNOW_LAYER = 'VIIRS_NOAA20_NDSI_Snow_Cover'
DAILY = ('weather_code', 'temperature_2m_max', 'temperature_2m_min', 'precipitation_sum', 'snowfall_sum',
         'wind_speed_10m_max', 'wind_gusts_10m_max')
WMO = {0: 'clear', 1: 'mostly clear', 2: 'partly cloudy', 3: 'overcast', 45: 'fog', 48: 'rime fog', 51: 'light drizzle',
       53: 'drizzle', 55: 'heavy drizzle', 56: 'freezing drizzle', 57: 'freezing drizzle', 61: 'light rain', 63: 'rain',
       65: 'heavy rain', 66: 'freezing rain', 67: 'freezing rain', 71: 'light snow', 73: 'snow', 75: 'heavy snow',
       77: 'snow grains', 80: 'showers', 81: 'showers', 82: 'heavy showers', 85: 'snow showers', 86: 'snow showers',
       95: 'thunderstorm', 96: 'thunder + hail', 99: 'thunder + hail'}


def _get(url, timeout):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def forecast(lat, lon, ele, days=7, timeout=10):
    """7-day daily forecast from the ECMWF IFS model, downscaled to `ele` m, plus the model snow depth now (m)."""
    q = dict(latitude=f'{lat:.4f}', longitude=f'{lon:.4f}', elevation=f'{ele:.0f}', daily=','.join(DAILY),
             hourly='snow_depth', models='ecmwf_ifs025', timezone='auto', forecast_days=days)
    try:
        d = json.loads(_get('https://api.open-meteo.com/v1/forecast?' + urllib.parse.urlencode(q), timeout))
        d['fetched'] = dt.datetime.now().strftime('%Y-%m-%d %H:%M')
        return d if d.get('daily', {}).get('time') else None
    except Exception:
        return None


def _wms(layer, bbox, size, time=None, timeout=20):
    from PIL import Image
    w, s, e, n = bbox
    q = dict(SERVICE='WMS', REQUEST='GetMap', VERSION='1.1.1', LAYERS=layer, STYLES='', SRS='EPSG:4326',
             BBOX=f'{w},{s},{e},{n}', WIDTH=size[0], HEIGHT=size[1], FORMAT='image/png', TRANSPARENT='true')
    if time: q['TIME'] = time
    return np.asarray(Image.open(io.BytesIO(_get(GIBS + '?' + urllib.parse.urlencode(q), timeout))).convert('RGBA'))


def snow(bbox, size, end, days=5):
    """Latest snow pixel seen over `days` days up to `end` (VIIRS NDSI snow cover, ~375 m). Clear pixels mean no
    snow seen OR cloud every day: the product cannot tell. Returns (rgba, first_day, last_day) or None."""
    img, got = None, []
    for k in range(days):
        day = end - dt.timedelta(days=k)
        try:
            a = _wms(SNOW_LAYER, bbox, size, day.isoformat())
        except Exception:
            continue
        got.append(day)
        img = a.copy() if img is None else np.where((img[..., 3:] == 0) & (a[..., 3:] > 0), a, img)   # newest wins
    return (img, min(got), max(got)) if got else None


def relief(bbox, size):
    try:
        return _wms('BlueMarble_ShadedRelief', bbox, size)
    except Exception:
        return None


def sun_times(lat, lon, day):
    """Civil dawn, sunrise, sunset, civil dusk for `day` in this machine's local time (NOAA approximation, ~1 min).
    shortcut: uses the server's time zone, fine while the maps are of the region the Pi sits in."""
    g = 2 * math.pi / 365 * (day.timetuple().tm_yday - 1)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dec = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
           - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    la = math.radians(lat)
    out = []
    for zen, sign in ((96, -1), (90.833, -1), (90.833, 1), (96, 1)):
        c = (math.cos(math.radians(zen)) - math.sin(la) * math.sin(dec)) / (math.cos(la) * math.cos(dec))
        if abs(c) > 1:
            out.append(None); continue                  # polar day / night
        mins = 720 - 4 * (lon - sign * math.degrees(math.acos(c))) - eqt
        utc = dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=mins)
        out.append(utc.astimezone())
    return out


if __name__ == '__main__':
    # self-check vs Open-Meteo for Skopje, 20 Dec 2026: sunrise 06:58, sunset 16:05 (run with TZ=Europe/Skopje)
    r, s = sun_times(41.9981, 21.4254, dt.date(2026, 12, 20))[1:3]
    assert abs((r.hour * 60 + r.minute) - (6 * 60 + 58)) <= 2 and abs((s.hour * 60 + s.minute) - (16 * 60 + 5)) <= 2, (r, s)
    print('sun ok', r.strftime('%H:%M'), s.strftime('%H:%M'))
