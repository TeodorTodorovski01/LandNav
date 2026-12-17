"""Local web app:  python app.py   ->  open http://127.0.0.1:8000"""
import os
import re
import threading

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from mapmaker.addons import ADDONS
from mapmaker.data import Dem, OsmDB
from mapmaker.render import layout, render
from mapmaker.tracks import read_track

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'output')
os.makedirs(OUT, exist_ok=True)

app = FastAPI(title='landnav-mapmaker')
osm = OsmDB(os.path.join(HERE, 'data', 'osm.sqlite'))
dem = Dem(os.path.join(HERE, 'data', 'dem'))
threading.Thread(target=osm.search, args=('warm up',), daemon=True).start()    # build the search index now (~20 s on the Pi)
lock = threading.Lock()          # matplotlib is not thread-safe: one map at a time


class Track(BaseModel):
    name: str = ''
    segs: list[list[tuple[float, float]]]      # [[lat, lon], ...] per segment


class Req(BaseModel):
    lat: float
    lon: float
    scale: int = 25000
    paper: str = 'A4'
    orientation: str = 'landscape'
    title: str | None = None
    canopy: float = 5.0
    fields: bool = False
    fences: bool = False
    mono: bool = False
    checkpoints: list[tuple[float, float]] = []
    sheets: list[tuple[int, int]] = [(0, 0)]     # (col, row) sheet offsets from the start sheet
    tracks: list[Track] = []                     # kept in the browser only: never stored on disk
    magnorth: bool = False
    steep: bool = False
    unnamed: bool = False                        # trail pages for unnamed paths / tracks too
    clipboard: bool = False                      # trails on the map's back, legend on the next sheet
    addons: list[str] = []                       # add-on pages, names from mapmaker.addons.ADDONS
    landmarks: bool = True                       # ring far-visible landmarks for resection
    places: bool = True                          # town / village / district names


@app.get('/api/search')
def search(q: str):
    return osm.search(q[:60])


@app.get('/api/footprint')
def footprint(lat: float, lon: float, scale: int = 25000, paper: str = 'A4', orientation: str = 'landscape',
              col: int = 0, row: int = 0):
    L = layout(lat, lon, scale, paper, orientation, col, row)
    return {'corners': L['corners'], 'width_m': L['E1'] - L['E0'], 'height_m': L['N1'] - L['N0']}


@app.post('/api/render')
def do_render(r: Req):
    if r.paper not in ('A4', 'A3') or r.orientation not in ('landscape', 'portrait') or not 2000 <= r.scale <= 250000 \
            or len(r.checkpoints) > 30 or not 1 <= len(r.sheets) <= 9 or len(set(r.sheets)) != len(r.sheets) \
            or any(abs(c) > 4 or abs(w) > 4 for c, w in r.sheets) or len(r.tracks) > 20 \
            or sum(len(sg) for t in r.tracks for sg in t.segs) > 200_000 \
            or any(not (-90 <= la <= 90 and -180 <= lo <= 180) for t in r.tracks for sg in t.segs for la, lo in sg):
        raise HTTPException(400, 'bad parameters')
    name = re.sub(r'[^\w-]+', '_', (r.title or '').strip()).strip('_')[:60]   # \w keeps Cyrillic
    if not name:
        raise HTTPException(400, 'give the map a name')
    if r.mono:
        name += '_bw'
    pdf, n = os.path.join(OUT, f'{name}.pdf'), 1
    while os.path.exists(pdf):      # never overwrite an earlier sheet
        n += 1
        pdf = os.path.join(OUT, f'{name}_{n}.pdf')
    with lock:
        try:
            info = render(r.lat, r.lon, osm, dem, pdf, scale=r.scale, paper=r.paper, orientation=r.orientation,
                          title=r.title, canopy=r.canopy, fields=r.fields, fences=r.fences, mono=r.mono,
                          checkpoints=r.checkpoints, sheets=r.sheets, tracks=[t.model_dump() for t in r.tracks],
                          magnorth=r.magnorth, steep=r.steep, places=r.places, unnamed=r.unnamed, landmarks=r.landmarks, clipboard=r.clipboard,
                          addons=[a for a in r.addons if a in ADDONS])
        except Exception as ex:
            raise HTTPException(500, f'{type(ex).__name__}: {ex}')
    url = lambda p: '/output/' + os.path.basename(p)
    return {'pdf': url(info['pdf']), 'pngs': [url(p) for p in info['pngs']], 'back_png': url(info['back_png']),
            'route_png': info['route_png'] and url(info['route_png']),
            'trails_png': info['trails_png'] and url(info['trails_png']),
            'declination': round(info['declination'], 2), 'grid_mag_mils': info['grid_mag_mils'],
            'osm_date': info['osm_date'], 'corners': info['corners'], 'checkpoints': info['checkpoints']}


@app.post('/api/track')
async def track(request: Request, name: str = 'track'):
    """Read one GPX / FIT (/.gz / .zip) file sent as the raw body. Nothing is saved."""
    data = await request.body()
    if not data or len(data) > 20_000_000:
        raise HTTPException(400, 'empty file or bigger than 20 MB')
    try:
        return await run_in_threadpool(read_track, data, name)
    except Exception as ex:       # a bad file is the user's input, not a server fault
        raise HTTPException(400, f'could not read {os.path.basename(name)}: {ex}')


@app.get('/')
def index():
    return FileResponse(os.path.join(HERE, 'static', 'index.html'))


app.mount('/output', StaticFiles(directory=OUT), name='output')
app.mount('/static', StaticFiles(directory=os.path.join(HERE, 'static')), name='static')

if __name__ == '__main__':
    import uvicorn
    import webbrowser
    host = os.environ.get('LANDNAV_HOST', '127.0.0.1')      # Pi: LANDNAV_HOST=0.0.0.0 (see landnav.service)
    port = int(os.environ.get('LANDNAV_PORT', '8000'))
    if host == '127.0.0.1':
        threading.Timer(1.5, webbrowser.open, [f'http://127.0.0.1:{port}']).start()
    uvicorn.run(app, host=host, port=port)
