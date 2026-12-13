"""Local web app:  python app.py   ->  open http://127.0.0.1:8000"""
import datetime as dt
import os
import re
import threading

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from mapmaker.data import Dem, OsmDB
from mapmaker.render import layout, render

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'output')
os.makedirs(OUT, exist_ok=True)

app = FastAPI(title='landnav-mapmaker')
osm = OsmDB(os.path.join(HERE, 'data', 'osm.sqlite'))
dem = Dem(os.path.join(HERE, 'data', 'dem'))
lock = threading.Lock()          # matplotlib is not thread-safe: one map at a time


class Req(BaseModel):
    lat: float
    lon: float
    scale: int = 25000
    paper: str = 'A4'
    orientation: str = 'landscape'
    title: str | None = None
    canopy: float = 5.0


@app.get('/api/footprint')
def footprint(lat: float, lon: float, scale: int = 25000, paper: str = 'A4', orientation: str = 'landscape'):
    L = layout(lat, lon, scale, paper, orientation)
    return {'corners': L['corners'], 'width_m': L['E1'] - L['E0'], 'height_m': L['N1'] - L['N0']}


@app.post('/api/render')
def do_render(r: Req):
    if r.paper not in ('A4', 'A3') or r.orientation not in ('landscape', 'portrait') or not 2000 <= r.scale <= 100000:
        raise HTTPException(400, 'bad parameters')
    name = re.sub(r'[^A-Za-z0-9_-]+', '_', (r.title or 'map').strip())[:40] or 'map'
    stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    pdf = os.path.join(OUT, f'{name}_1-{r.scale}_{stamp}.pdf')
    with lock:
        try:
            info = render(r.lat, r.lon, osm, dem, pdf, scale=r.scale, paper=r.paper, orientation=r.orientation,
                          title=r.title, canopy=r.canopy)
        except Exception as ex:
            raise HTTPException(500, f'{type(ex).__name__}: {ex}')
    return {'pdf': '/output/' + os.path.basename(info['pdf']), 'png': '/output/' + os.path.basename(info['png']),
            'declination': round(info['declination'], 2), 'grid_mag_mils': info['grid_mag_mils'],
            'osm_date': info['osm_date'], 'corners': info['corners']}


@app.get('/')
def index():
    return FileResponse(os.path.join(HERE, 'static', 'index.html'))


app.mount('/output', StaticFiles(directory=OUT), name='output')
app.mount('/static', StaticFiles(directory=os.path.join(HERE, 'static')), name='static')

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=8000)
