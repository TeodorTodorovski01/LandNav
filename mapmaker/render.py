"""Render one land-navigation map sheet (PDF + PNG preview) from OSM + Copernicus DEM."""
import datetime as dt
import math

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.collections import LineCollection
from matplotlib.patches import PathPatch, Polygon as MPoly, Rectangle
from matplotlib.path import Path
from scipy.ndimage import gaussian_filter, maximum_filter
from shapely.geometry import LineString, box, shape

from .geo import Grid, declination, deg_min, latin, mgrs, mils

plt.rcParams.update({'font.family': ['Liberation Sans Narrow', 'DejaVu Sans'],
                     'pdf.fonttype': 42, 'hatch.linewidth': 0.35})
PAPER = {'A4': (210, 297), 'A3': (297, 420)}
SIDE, BAND, TOP = 17, 46, 17          # paper margins (mm)

C_WOOD, C_SCRUB, C_BUILT, C_CONT, C_WATER = '#c4e3a6', '#e3f0d0', '#ecdcd2', '#a15c25', '#1f78c8'
HALO = [pe.withStroke(linewidth=1.7, foreground='white')]
HALO_S = [pe.withStroke(linewidth=1.2, foreground='white')]


def layout(lat, lon, scale=25000, paper='A4', orientation='landscape'):
    """Sheet geometry: UTM frame (metres) centred on lat/lon and its corners in lat/lon."""
    pw, ph = PAPER[paper]
    if orientation == 'landscape':
        pw, ph = ph, pw
    fw_mm, fh_mm = pw - 2 * SIDE, ph - BAND - TOP
    g = Grid(lat, lon)
    ec, nc = g.fwd.transform(lon, lat)
    w_m, h_m = round(fw_mm * scale / 1000 / 10) * 10, round(fh_mm * scale / 1000 / 10) * 10
    e0, n0 = round((ec - w_m / 2) / 10) * 10, round((nc - h_m / 2) / 10) * 10
    corners = [g.inv.transform(e, n) for e, n in ((e0, n0), (e0 + w_m, n0), (e0 + w_m, n0 + h_m), (e0, n0 + h_m))]
    return dict(grid=g, E0=e0, E1=e0 + w_m, N0=n0, N1=n0 + h_m, PW=pw, PH=ph, scale=scale,
                MW=w_m / scale * 1000, MH=h_m / scale * 1000, corners=[[la, lo] for lo, la in corners])


def _polys(g):
    return [g['coordinates']] if g['type'] == 'Polygon' else g['coordinates'] if g['type'] == 'MultiPolygon' else []


def render(lat, lon, osm, dem, out_pdf, scale=25000, paper='A4', orientation='landscape', title=None,
           canopy=5.0, when=None, preview_dpi=130):
    L = layout(lat, lon, scale, paper, orientation)
    G = L['grid']; E0, E1, N0, N1 = L['E0'], L['E1'], L['N0'], L['N1']
    PW, PH, MW, MH = L['PW'], L['PH'], L['MW'], L['MH']
    K = scale / 25000                       # symbol offsets below were designed in metres at 1:25 000
    RES = max(4.0, scale / 2500)
    CI = 10 if scale <= 30000 else 20
    MX0, MY0 = (PW - MW) / 2, BAND
    when = when or dt.date.today()

    def fwd(c):
        a = np.asarray(c, float)
        x, y = G.fwd.transform(a[:, 0], a[:, 1])
        return np.column_stack([x, y])

    def inframe(e, n, m=0):
        return E0 + m <= e <= E1 - m and N0 + m <= n <= N1 - m

    # ------------------------------------------------------------------ OSM
    pad = 600
    lo_c, la_c = G.inv.transform([E0 - pad, E1 + pad, E0 - pad, E1 + pad], [N0 - pad, N0 - pad, N1 + pad, N1 + pad])
    feats = osm.query(min(lo_c), min(la_c), max(lo_c), max(la_c))
    FR = box(E0 - pad, N0 - pad, E1 + pad, N1 + pad)
    layers = {k: [] for k in ('forest', 'scrub', 'orchard', 'builtup', 'cemetery', 'water', 'building', 'rock')}
    lines, points, trail_names, hike = {}, [], [], []

    def addl(k, xy):
        lines.setdefault(k, []).append(xy)

    for f in feats:
        p, g = f['properties'], f['geometry']
        lu, nat = p.get('landuse'), p.get('natural')
        if g['type'] in ('Polygon', 'MultiPolygon'):
            k = None
            if 'building' in p and p['building'] not in ('roof', 'construction'): k = 'building'
            elif lu == 'forest' or nat == 'wood': k = 'forest'
            elif nat in ('scrub', 'heath'): k = 'scrub'
            elif lu in ('orchard', 'vineyard'): k = 'orchard'
            elif lu in ('residential', 'industrial', 'commercial', 'retail', 'construction', 'garages', 'railway', 'military'): k = 'builtup'
            elif lu == 'cemetery' or p.get('amenity') == 'grave_yard': k = 'cemetery'
            elif nat == 'water' or lu in ('reservoir', 'basin') or p.get('water') or p.get('waterway') == 'riverbank': k = 'water'
            elif lu == 'quarry' or nat in ('bare_rock', 'scree'): k = 'rock'
            if k:
                for poly in _polys(g):
                    rings = [fwd(r) for r in poly if len(r) > 2]
                    if rings and FR.intersects(box(*rings[0].min(0), *rings[0].max(0))):
                        layers[k].append(rings)
            cen = None
            def centre():
                c = shape(g).representative_point(); return G.fwd.transform(c.x, c.y)
            if p.get('industrial') == 'communication' or p.get('man_made') in ('mast', 'communications_tower'):
                points.append(('mast', *centre(), 'comms tower'))
            if p.get('amenity') == 'place_of_worship':
                points.append(('mosque' if p.get('religion') == 'muslim' else 'church', *centre(), latin(p.get('name', ''))))
            if p.get('amenity') == 'shelter': points.append(('shelter', *centre(), ''))
            if p.get('amenity') == 'parking': hike.append(('parking', *centre()))
            if p.get('water') in ('lake', 'reservoir') and p.get('name'): points.append(('watername', *centre(), latin(p['name'])))
            continue
        if g['type'] == 'LineString':
            xy = fwd(g['coordinates'])
            if not FR.intersects(box(*xy.min(0), *xy.max(0))):
                continue
            hw = p.get('highway')
            if p.get('_routes'): addl('marked', xy)
            if hw in ('path', 'footway', 'track', 'cycleway', 'bridleway', 'steps') and p.get('name'):
                trail_names.append((latin(p['name']), xy))
            if hw:
                if hw in ('motorway', 'trunk', 'primary', 'motorway_link', 'trunk_link', 'primary_link'): addl('r1', xy)
                elif hw in ('secondary', 'secondary_link'): addl('r2', xy)
                elif hw in ('tertiary', 'tertiary_link'): addl('r3', xy)
                elif hw in ('unclassified', 'residential', 'living_street', 'road'): addl('r4', xy)
                elif hw in ('service', 'pedestrian'): addl('svc', xy)
                elif hw == 'track': addl('track', xy)
                elif hw in ('path', 'bridleway', 'cycleway', 'steps') or (hw == 'footway' and p.get('footway') not in ('sidewalk', 'crossing')):
                    addl('path', xy)
            elif p.get('railway') in ('rail', 'narrow_gauge'): addl('rail', xy)
            elif p.get('waterway') in ('river', 'canal'):
                addl('river', xy)
                if p.get('name'): points.append(('watername', *xy[len(xy) // 2], latin(p['name'])))
            elif p.get('waterway') in ('stream', 'drain', 'ditch'):
                addl('stream', xy)
                if p.get('name'): points.append(('watername', *xy[len(xy) // 2], latin(p['name'])))
            elif p.get('waterway') == 'dam' or p.get('man_made') == 'dam': addl('dam', xy)
            elif p.get('power') == 'line': addl('power', xy)
            elif p.get('aerialway') in ('cable_car', 'gondola', 'chair_lift', 'drag_lift'): addl('aerial', xy)
            elif p.get('natural') == 'cliff': addl('cliff', xy)
            elif p.get('man_made') == 'cross':
                c = xy.mean(0); points.append(('cross', c[0], c[1], latin(p.get('name:en') or p.get('name', ''))))
            continue
        lo, la = g['coordinates']; e, n = G.fwd.transform(lo, la)
        if not inframe(e, n, -60):
            continue
        nm = latin(p.get('name', ''))
        if p.get('tourism') == 'viewpoint' and not any(ch.isdigit() for ch in p.get('name', '')): hike.append(('view', e, n))
        if p.get('tourism') == 'information' and p.get('information') in ('board', 'map', 'guidepost'): hike.append(('info', e, n))
        if p.get('tourism') == 'picnic_site' or p.get('leisure') == 'picnic_table': hike.append(('picnic', e, n))
        if p.get('amenity') == 'parking': hike.append(('parking', e, n))
        if p.get('barrier') in ('gate', 'lift_gate'): hike.append(('gate', e, n))
        if p.get('natural') == 'peak': points.append(('peak', e, n, nm, p.get('ele')))
        elif p.get('natural') == 'cave_entrance': points.append(('cave', e, n, nm))
        elif p.get('natural') == 'spring': points.append(('spring', e, n, nm.replace('izvor ', '').replace('Izvor ', '')))
        elif p.get('amenity') == 'drinking_water': points.append(('water', e, n, ''))
        elif p.get('tourism') in ('alpine_hut', 'wilderness_hut'): points.append(('hut', e, n, nm))
        elif p.get('man_made') in ('tower', 'mast', 'communications_tower'):
            points.append(('tower', e, n, 'obs. tower' if 'observation' in p.get('tower:type', '') else ''))
        elif p.get('historic') in ('ruins', 'archaeological_site', 'castle', 'fort'): points.append(('ruin', e, n, nm))
        elif p.get('amenity') == 'place_of_worship': points.append(('church', e, n, nm.replace('Manastir ', 'Man. ')))
        elif p.get('amenity') == 'shelter': points.append(('shelter', e, n, ''))
        elif p.get('aerialway') == 'station': points.append(('station', e, n, ''))
        elif p.get('place') in ('city', 'town', 'village', 'hamlet', 'suburb', 'neighbourhood', 'locality', 'quarter'):
            points.append(('place', e, n, nm, p.get('place')))

    # ------------------------------------------------------------------ elevation
    padm = 400
    ge = np.arange(E0 - padm, E1 + padm + 1, RES); gn = np.arange(N0 - padm, N1 + padm + 1, RES)
    GE, GN = np.meshgrid(ge, gn)
    lon_g, lat_g = G.inv.transform(GE.ravel(), GN.ravel())
    H = dem.sample(np.asarray(lon_g), np.asarray(lat_g)).reshape(GE.shape)
    H = gaussian_filter(H, max(0.8, 12 / RES))
    if canopy and layers['forest']:
        # Copernicus is a surface model (radar sees tree crowns): lower the woods a little
        from rasterio.features import rasterize
        from rasterio.transform import Affine
        from shapely.geometry import Polygon
        tr = Affine(RES, 0, ge[0] - RES / 2, 0, RES, gn[0] - RES / 2)
        shapes = [Polygon(r[0], r[1:]) for r in layers['forest']]
        m = rasterize(((s, 1) for s in shapes if s.is_valid), out_shape=H.shape, transform=tr, fill=0, dtype='uint8')
        H = H - canopy * gaussian_filter(m.astype(np.float32), 25 / RES)
    inF = (GE >= E0) & (GE <= E1) & (GN >= N0) & (GN <= N1)

    # ------------------------------------------------------------------ figure
    MM = 1 / 25.4
    fig = plt.figure(figsize=(PW * MM, PH * MM))
    P = fig.add_axes([0, 0, 1, 1]); P.set_axis_off(); P.set_xlim(0, PW); P.set_ylim(0, PH)
    ax = fig.add_axes([MX0 / PW, MY0 / PH, MW / PW, MH / PH])
    ax.set_xlim(E0, E1); ax.set_ylim(N0, N1); ax.set_aspect('equal'); ax.set_axis_off()

    def fill(rl, fc, ec='none', lw=0, hatch=None, z=1):
        if not rl: return
        verts, codes = [], []
        for rings in rl:
            for r in rings:
                verts.append(r); codes.append(np.r_[Path.MOVETO, np.full(len(r) - 2, Path.LINETO), Path.CLOSEPOLY])
        ax.add_patch(PathPatch(Path(np.concatenate(verts), np.concatenate(codes)), fc=fc, ec=ec, lw=lw, hatch=hatch, zorder=z))

    fill(layers['builtup'], C_BUILT, z=1)
    fill(layers['rock'], '#eeeeee', ec='#777', hatch='..', z=1)
    fill(layers['scrub'], C_SCRUB, ec='#8fbf6a', hatch='....', z=2)
    fill(layers['orchard'], C_SCRUB, ec='#6aa84f', hatch='oo', z=2)
    fill(layers['forest'], C_WOOD, z=3)
    fill(layers['cemetery'], 'none', ec='#555', hatch='++', z=3)

    dzdx = np.gradient(H, RES, axis=1); dzdy = np.gradient(H, RES, axis=0)
    slope = np.arctan(np.hypot(dzdx, dzdy)); aspect = np.arctan2(-dzdx, dzdy)
    az, alt = math.radians(315), math.radians(45)
    shade = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - math.pi / 2 - aspect)
    rgba = np.zeros(H.shape + (4,)); rgba[..., :3] = 0.18; rgba[..., 3] = np.clip((0.80 - shade) * 0.42, 0, 0.30)
    ax.imshow(rgba, origin='lower', extent=(ge[0] - RES / 2, ge[-1] + RES / 2, gn[0] - RES / 2, gn[-1] + RES / 2),
              zorder=4, interpolation='bilinear')
    fill(layers['water'], '#a6d4f2', ec=C_WATER, lw=0.35, z=5)

    lev = np.arange(math.floor(H.min() / CI) * CI, H.max() + CI, CI)
    idx = lev[lev % (5 * CI) == 0]
    ax.contour(GE, GN, H, levels=[l for l in lev if l % (5 * CI)], colors=C_CONT, linewidths=0.27, zorder=6)
    if len(idx):
        ci = ax.contour(GE, GN, H, levels=idx, colors=C_CONT, linewidths=0.68, zorder=6)
        for t in ax.clabel(ci, fmt='%d', fontsize=4.6, inline=True, inline_spacing=1.5, colors=C_CONT):
            t.set_zorder(6.5)

    def lc(segs, **kw):
        if segs: ax.add_collection(LineCollection(segs, capstyle='round', joinstyle='round', **kw))
    lc(lines.get('stream'), colors=C_WATER, linewidths=0.75, zorder=7)
    lc(lines.get('river'), colors=C_WATER, linewidths=1.4, zorder=7)
    fill(layers['building'], '#3c3c3c', z=8)
    lc(lines.get('marked'), colors='#e0201b', linewidths=2.6, alpha=0.55, zorder=8.5)
    roads = [('r4', 1.7, 1.0, 'white'), ('r3', 2.2, 1.45, '#ffe680'), ('r2', 2.6, 1.85, '#f6a54a'), ('r1', 3.0, 2.2, '#e8473a')]
    for k, wc, wf, c in roads: lc(lines.get(k), colors='black', linewidths=wc, zorder=9)
    for k, wc, wf, c in roads: lc(lines.get(k), colors=c, linewidths=wf, zorder=9.5)
    lc(lines.get('rail'), colors='black', linewidths=1.6, zorder=9)
    lc(lines.get('rail'), colors='white', linewidths=0.8, linestyles=[(0, (4, 4))], zorder=9.5)
    lc(lines.get('svc'), colors='black', linewidths=0.55, zorder=9.5)
    lc(lines.get('track'), colors='black', linewidths=0.85, linestyles=[(0, (4, 1.6))], zorder=9.5)
    lc(lines.get('path'), colors='black', linewidths=0.6, linestyles=[(0, (1.8, 1.4))], zorder=9.5)
    lc(lines.get('dam'), colors='black', linewidths=2.2, zorder=9.6)
    lc(lines.get('power'), colors='#333', linewidths=0.45, zorder=10)
    for seg in lines.get('power', []): ax.plot(seg[:, 0], seg[:, 1], 'o', ms=1.3, mfc='#333', mec='none', zorder=10)

    def ticks_along(seg, every, length, both=False, **kw):
        Ls = LineString(seg)
        for i in range(1, int(Ls.length // every) + 1):
            d = i * every; p0 = Ls.interpolate(d); p1 = Ls.interpolate(min(d + 1, Ls.length))
            dx, dy = p1.x - p0.x, p1.y - p0.y; nr = math.hypot(dx, dy) or 1
            nx, ny = -dy / nr * length, dx / nr * length
            ax.plot([p0.x - (nx if both else 0), p0.x + nx], [p0.y - (ny if both else 0), p0.y + ny], **kw)
    for seg in lines.get('aerial', []):
        ax.plot(seg[:, 0], seg[:, 1], color='black', lw=0.9, zorder=11); ticks_along(seg, 4.5 * scale / 1000, 0.9 * scale / 1000, True, color='black', lw=0.9, zorder=11)
    for seg in lines.get('cliff', []):
        ax.plot(seg[:, 0], seg[:, 1], color='black', lw=0.8, zorder=11); ticks_along(seg, 0.55 * scale / 1000, 0.6 * scale / 1000, color='black', lw=0.5, zorder=11)

    # ------------------------------------------------------------------ UTM grid
    GX = list(range(int(math.ceil(E0 / 1000)) * 1000, int(E1) + 1, 1000))
    GY = list(range(int(math.ceil(N0 / 1000)) * 1000, int(N1) + 1, 1000))
    for e in GX: ax.axvline(e, color='black', lw=0.45, zorder=12)
    for n in GY: ax.axhline(n, color='black', lw=0.45, zorder=12)
    step = 80 * scale / 1000
    for e in GX:
        for n in np.arange(N0 + step / 2, N1, step):
            ax.text(e + 0.5 * scale / 1000, n, f'{(e // 1000) % 100:02d}', fontsize=5.6, fontweight='bold', path_effects=HALO_S, zorder=17)
    for n in GY:
        for e in np.arange(E0 + step / 2, E1, step):
            ax.text(e, n + 0.5 * scale / 1000, f'{(n // 1000) % 100:02d}', fontsize=5.6, fontweight='bold', path_effects=HALO_S, zorder=17)

    # spot heights (local maxima of the DEM)
    peaks = [(p[1], p[2]) for p in points if p[0] == 'peak']
    WIN = max(3, int(6 * scale / 1000 / RES))
    mx = maximum_filter(H, size=2 * WIN + 1)
    inS = (GE > E0 + 2 * K * 50) & (GE < E1 - 2 * K * 50) & (GN > N0 + 2 * K * 50) & (GN < N1 - 2 * K * 50)
    spots = []
    for r, c in np.argwhere((H == mx) & inS):
        e, n = GE[r, c], GN[r, c]
        sub = H[max(0, r - WIN):r + WIN + 1, max(0, c - WIN):c + WIN + 1]
        if H[r, c] - sub.min() < 1.2 * CI: continue
        if any(math.hypot(e - a, n - b) < 6 * scale / 1000 for a, b in peaks) or any(math.hypot(e - a, n - b) < 6 * scale / 1000 for a, b, _ in spots):
            continue
        spots.append((e, n, H[r, c]))
    for e, n, h in spots:
        ax.plot(e, n, 'o', ms=1.4, color='black', zorder=13)
        ax.text(e + 35 * K, n + 15 * K, f'{h:.0f}', fontsize=5.0, zorder=13, path_effects=HALO_S)

    # ------------------------------------------------------------------ symbols
    def tx(e, n, s, **kw):
        kw.setdefault('fontsize', 4.9); kw.setdefault('path_effects', HALO_S); kw.setdefault('zorder', 15)
        if s and inframe(e, n, 20 * K): ax.text(e, n, s, **kw)
    used = []

    def sym(kind, e, n, label='', extra=None):
        kw = dict(zorder=14)
        if kind == 'peak':
            ax.plot(e, n, '^', ms=4.2, color='black', **kw)
            tx(e + 90 * K, n + 30 * K, label, fontsize=6.4, fontweight='bold', path_effects=HALO)
            if extra: tx(e + 90 * K, n - 105 * K, extra, fontsize=5.6, path_effects=HALO)
        elif kind == 'spring':
            ax.plot(e, n, 'o', ms=2.6, mfc='white', mec=C_WATER, mew=0.8, **kw)
            tx(e + 45 * K, n - 40 * K, label, color=C_WATER, style='italic')
        elif kind == 'water': ax.plot(e, n, 'o', ms=2.2, mfc=C_WATER, mec='white', mew=0.3, **kw)
        elif kind == 'hut':
            ax.plot(e, n, 's', ms=3.0, mfc='white', mec='black', mew=0.7, **kw); ax.plot(e, n + 22 * K, '^', ms=2.2, mfc='black', mec='none', **kw)
            tx(e + 90 * K, n - 120 * K, label)
        elif kind == 'tower':
            ax.plot(e, n, 'o', ms=2.8, mfc='white', mec='black', mew=0.7, **kw); ax.plot(e, n, 'o', ms=0.9, color='black', **kw)
            if not any(math.hypot(e - a, n - b) < 200 * K for a, b in peaks): tx(e + 45 * K, n + 25 * K, label)
        elif kind == 'mast':
            ax.plot([e - 25 * K, e, e + 25 * K], [n - 50 * K, n + 55 * K, n - 50 * K], color='black', lw=0.8, **kw)
            tx(e + 45 * K, n - 25 * K, label)
        elif kind == 'cross':
            ax.plot([e, e], [n - 55 * K, n + 55 * K], color='black', lw=1.2, **kw); ax.plot([e - 30 * K, e + 30 * K], [n + 20 * K, n + 20 * K], color='black', lw=1.2, **kw)
            tx(e - 70 * K, n - 40 * K, label, fontsize=5.4, ha='right', path_effects=HALO)
        elif kind == 'church':
            ax.plot([e, e], [n - 35 * K, n + 35 * K], color='black', lw=0.8, **kw); ax.plot([e - 20 * K, e + 20 * K], [n + 12 * K, n + 12 * K], color='black', lw=0.8, **kw)
            ax.plot(e, n - 35 * K, 'o', ms=1.6, color='black', **kw)
            if label and not any(math.hypot(e - a, n - b) < 200 * K for a, b in used) and \
                    not any(q[0] == 'place' and math.hypot(e - q[1], n - q[2]) < 300 * K for q in points):
                tx(e + 45 * K, n - 25 * K, label); used.append((e, n))
        elif kind == 'mosque': ax.plot(e, n, 'o', ms=2.2, color='black', **kw)
        elif kind == 'ruin':
            ax.plot(e, n, 's', ms=3.0, mfc='none', mec='black', mew=0.6, **kw); ax.plot(e, n, 'x', ms=2.0, color='black', mew=0.5, **kw)
            tx(e + 50 * K, n + 30 * K, label, style='italic')
        elif kind == 'cave':
            ax.plot(e, n, marker=r'$\cap$', ms=4.5, color='black', **kw); tx(e + 50 * K, n - 30 * K, label, style='italic')
        elif kind == 'shelter': ax.plot(e, n, marker=(3, 0, 0), ms=2.6, mfc='white', mec='black', mew=0.5, **kw)
        elif kind == 'station': ax.plot(e, n, 's', ms=2.6, color='black', **kw)

    seen = []
    for p in points:
        if p[0] in ('church', 'mosque'):
            if any(math.hypot(p[1] - a, p[2] - b) < 40 for a, b in seen): continue
            seen.append((p[1], p[2]))
        if p[0] == 'peak': sym('peak', p[1], p[2], p[3], p[4])
        elif p[0] not in ('place', 'watername'): sym(p[0], *p[1:4])
    if scale <= 30000:
        for k, e, n in hike:
            if not inframe(e, n): continue
            if k == 'view': ax.plot(e, n, marker=(5, 1, 0), ms=4.0, mfc='white', mec='black', mew=0.5, zorder=14)
            elif k == 'info':
                ax.plot(e, n, 's', ms=2.6, mfc='#f5d000', mec='black', mew=0.5, zorder=14)
                ax.text(e, n, 'i', fontsize=3.6, ha='center', va='center', fontweight='bold', zorder=14.5)
            elif k == 'picnic': ax.plot(e, n, marker='$\\pi$', ms=3.6, color='#2d6a1f', zorder=14)
            elif k == 'parking':
                ax.text(e, n, 'P', fontsize=5.4, fontweight='bold', color='white', ha='center', va='center', zorder=14,
                        bbox=dict(boxstyle='square,pad=0.15', fc='#1f5fbf', ec='none'))
            elif k == 'gate': ax.plot(e, n, marker='|', ms=3.5, mew=1.2, color='black', zorder=14)
    for p in points:
        if p[0] == 'place':
            _, e, n, nm, kind = p
            big = kind in ('city', 'town', 'village', 'suburb')
            tx(e, n + 60 * K, nm.upper() if big else nm, fontsize=7.0 if big else 5.6, ha='center', va='bottom',
               fontweight='bold' if big else 'normal', style='normal' if big else 'italic', path_effects=HALO, zorder=16)
    done = set()
    for p in points:
        if p[0] == 'watername' and p[3] not in done and inframe(p[1], p[2], 300 * K):
            done.add(p[3]); tx(p[1], p[2], p[3], fontsize=5.6, color=C_WATER, style='italic', fontweight='bold')
    if scale <= 30000:
        done = set()
        for nm, xy in trail_names:
            Ls = LineString(xy)
            if nm in done or Ls.length < 50 * K * 3: continue
            mid = Ls.interpolate(0.5, normalized=True); p2 = Ls.interpolate(min(Ls.length, Ls.project(mid) + 20))
            if not inframe(mid.x, mid.y, 60 * K): continue
            ang = math.degrees(math.atan2(p2.y - mid.y, p2.x - mid.x))
            ang = ang - 180 if ang > 90 else ang + 180 if ang < -90 else ang
            done.add(nm)
            ax.text(mid.x, mid.y, nm, fontsize=4.9, style='italic', color='#7a1a10', rotation=ang, rotation_mode='anchor',
                    ha='center', va='bottom', path_effects=HALO_S, zorder=15.5)
    ax.add_patch(Rectangle((E0, N0), E1 - E0, N1 - N0, fill=False, lw=1.0, ec='black', zorder=20, clip_on=False))

    # ------------------------------------------------------------------ frame labels
    def emm(e): return MX0 + (e - E0) / scale * 1000
    def nmm(n): return MY0 + (n - N0) / scale * 1000
    for i, e in enumerate(GX):
        s = f'{e:06d}'; lbl = '$^{' + s[0] + '}$' + s[1:3]
        P.text(emm(e), MY0 - 1.6, lbl + ('$^{000\\mathrm{m}E}$' if i == 0 else ''), fontsize=9, ha='center', va='top', fontweight='bold')
        P.text(emm(e), MY0 + MH + 1.6, lbl, fontsize=9, ha='center', va='bottom', fontweight='bold')
    for n in GY:
        s = f'{n:07d}'; lbl = '$^{' + s[:2] + '}$' + s[2:4]
        P.text(MX0 - 1.6, nmm(n), lbl, fontsize=9, ha='right', va='center', fontweight='bold')
        P.text(MX0 + MW + 1.6, nmm(n), lbl, fontsize=9, ha='left', va='center', fontweight='bold')
    if scale <= 30000:     # 100 m ticks around the frame
        for e in range(int(math.ceil(E0 / 100)) * 100, int(E1) + 1, 100):
            if e % 1000 == 0: continue
            t = 1.3 if e % 500 else 2.0
            for y0, d in ((MY0, -t), (MY0 + MH, t)): P.plot([emm(e)] * 2, [y0, y0 + d], color='black', lw=0.4)
            if e % 500 == 0 and scale <= 15000:
                for y0, va in ((MY0 - 2.2, 'top'), (MY0 + MH + 2.2, 'bottom')): P.text(emm(e), y0, '5', fontsize=4.6, ha='center', va=va, color='#444')
        for n in range(int(math.ceil(N0 / 100)) * 100, int(N1) + 1, 100):
            if n % 1000 == 0: continue
            t = 1.3 if n % 500 else 2.0
            for x0, d in ((MX0, -t), (MX0 + MW, t)): P.plot([x0, x0 + d], [nmm(n)] * 2, color='black', lw=0.4)
            if n % 500 == 0 and scale <= 15000:
                P.text(MX0 - 2.6, nmm(n), '5', fontsize=4.6, ha='right', va='center', color='#444')
                P.text(MX0 + MW + 2.6, nmm(n), '5', fontsize=4.6, ha='left', va='center', color='#444')
    tick_min = 0.5 if scale <= 15000 else 1.0 if scale <= 30000 else 2.0

    def dms(v, h):
        d = int(abs(v)); m = (abs(v) - d) * 60
        return f"{d}°{m:04.1f}'{h}"
    lo_a, la_a = G.inv.transform([E0, E1, E0, E1], [N0, N0, N1, N1])
    for m in np.arange(math.ceil(min(lo_a) * 60 / tick_min), math.floor(max(lo_a) * 60 / tick_min) + 1) * tick_min:
        es = np.linspace(E0, E1, 4000); lo_e, _ = G.inv.transform(es, np.full_like(es, N0)); i = np.argmin(abs(lo_e - m / 60))
        if abs(lo_e[i] - m / 60) > 2e-5: continue
        ax.plot([es[i]] * 2, [N0, N0 + 25 * K * 2.5], color='#1f5fbf', lw=0.6, zorder=17)
        ax.plot([es[i]] * 2, [N1, N1 - 25 * K * 2.5], color='#1f5fbf', lw=0.6, zorder=17)
        ax.text(es[i], N0 + 30 * K * 2.5, dms(m / 60, 'E' if m >= 0 else 'W'), fontsize=4.3, ha='center', va='bottom', color='#1f5fbf', path_effects=HALO_S, zorder=17)
    for m in np.arange(math.ceil(min(la_a) * 60 / tick_min), math.floor(max(la_a) * 60 / tick_min) + 1) * tick_min:
        ns = np.linspace(N0, N1, 4000); _, la_e = G.inv.transform(np.full_like(ns, E0), ns); i = np.argmin(abs(la_e - m / 60))
        if abs(la_e[i] - m / 60) > 2e-5: continue
        ax.plot([E0, E0 + 25 * K * 2.5], [ns[i]] * 2, color='#1f5fbf', lw=0.6, zorder=17)
        ax.plot([E1, E1 - 25 * K * 2.5], [ns[i]] * 2, color='#1f5fbf', lw=0.6, zorder=17)
        ax.text(E0 + 30 * K * 2.5, ns[i], dms(m / 60, 'N' if m >= 0 else 'S'), fontsize=4.3, ha='left', va='center', color='#1f5fbf', path_effects=HALO_S, zorder=17)

    # ------------------------------------------------------------------ title
    sc = f'{scale:,}'.replace(',', ' ')
    gzd = mgrs(lat, lon, 0)
    P.text(MX0, PH - 4.2, (title or f'MAP  {lat:.4f}°N  {lon:.4f}°E').upper(), fontsize=12.5, fontweight='bold', va='top')
    P.text(MX0, PH - 9.4, f'LAND NAVIGATION MAP   1 : {sc}', fontsize=6.8, va='top')
    P.text(MX0 + MW, PH - 4.2, f'UTM {G.zone}N · WGS 84 · MGRS {gzd[:3]} {gzd[3:5]}', fontsize=6.6, ha='right', va='top', fontweight='bold')
    P.text(MX0 + MW, PH - 9.4, f'CONTOUR INTERVAL {CI} m (index {5 * CI} m)', fontsize=6.2, ha='right', va='top')

    # scale bar
    unit = scale / 100          # metres per 10 mm
    bx0, by0 = MX0 + 13, 35.2
    for i in range(5): P.add_patch(Rectangle((bx0 + i * 2, by0), 2, 1.3, fc='black' if i % 2 == 0 else 'white', ec='black', lw=0.35))
    for i in range(5): P.add_patch(Rectangle((bx0 + 10 + i * 10, by0), 10, 1.3, fc='white' if i % 2 == 0 else 'black', ec='black', lw=0.35))
    fmt = lambda v: f'{v / 1000:g} km' if v >= 1000 else f'{v:g} m'
    for i, xx in enumerate([bx0] + [bx0 + 10 * k for k in range(1, 7)]):
        v = unit if i == 0 else unit * (i - 1)
        P.text(xx, by0 + 1.8, fmt(v) if i in (0, 6) else (f'{v:g}' if v < 1000 else f'{v / 1000:g}'), fontsize=5.0, ha='center', va='bottom')
    P.text(MX0, by0 + 0.6, f'1:{sc}', fontsize=6.4, fontweight='bold', va='center')
    P.text(bx0 + 66, by0 + 2.2, f'1 cm = {fmt(scale / 100)}  ·  1 mm = {fmt(scale / 1000)}  ·  grid square 1 km = {1e6 / scale:g} mm', fontsize=5.4, va='center')
    P.text(bx0 + 66, by0 - 0.6, ('Edge ticks every 100 m  ·  ' if scale <= 30000 else '') + f"blue ticks: every {tick_min:g}' of lat/long", fontsize=5.0, va='center', color='#333')

    # ------------------------------------------------------------------ legend
    cols = [MX0, MX0 + 40, MX0 + 80]
    st = {'c': 0, 'y': 31.0}

    def row(draw, text):
        x, y = cols[st['c']], st['y']
        draw(x, y); P.text(x + 9.5, y, text, fontsize=5.1, va='center')
        st['y'] -= 3.15
        if st['y'] < 3: st['c'] += 1; st['y'] = 31.0

    def Ln(c, w, ls='-', casing=None):
        def d(x, y):
            if casing: P.plot([x, x + 8], [y, y], color='black', lw=casing, solid_capstyle='butt')
            P.plot([x, x + 8], [y, y], color=c, lw=w, ls=ls, solid_capstyle='butt')
        return d

    def Ar(fc, hatch=None, ec='none'):
        def d(x, y): P.add_patch(Rectangle((x, y - 1.3), 8, 2.6, fc=fc, ec=ec, hatch=hatch, lw=0))
        return d

    def D(fn): return fn
    row(Ln('#e8473a', 2.2, casing=3.0), 'Main road')
    row(Ln('#f6a54a', 1.85, casing=2.6), 'Secondary road')
    row(Ln('#ffe680', 1.45, casing=2.2), 'Tertiary road')
    row(Ln('white', 1.0, casing=1.7), 'Minor road')
    row(Ln('black', 0.55), 'Service road, access')
    row(Ln('black', 0.85, ls=(0, (4, 1.6))), 'Track (unpaved)')
    row(Ln('black', 0.6, ls=(0, (1.8, 1.4))), 'Footpath / trail')
    row(D(lambda x, y: (P.plot([x, x + 8], [y, y], color='#e0201b', lw=2.6, alpha=0.55, solid_capstyle='butt'),
                        P.plot([x, x + 8], [y, y], color='black', lw=0.6, ls=(0, (1.8, 1.4))))), 'Marked hiking route')
    row(D(lambda x, y: P.text(x + 4, y, 'Trail name', fontsize=4.3, style='italic', color='#7a1a10', ha='center', va='center')), 'Trail name (OSM)')

    def cable(x, y):
        P.plot([x, x + 8], [y, y], color='black', lw=0.9)
        for xx in (x + 2.5, x + 5.5): P.plot([xx, xx], [y - 0.9, y + 0.9], color='black', lw=0.9)
    row(cable, 'Cable car / lift')
    row(D(lambda x, y: (P.plot([x, x + 8], [y, y], color='#333', lw=0.45), P.plot([x + 1, x + 4, x + 7], [y] * 3, 'o', ms=1.3, color='#333'))), 'Power line, pylons')
    row(D(lambda x, y: (P.plot([x, x + 8], [y + 0.7, y + 0.7], color=C_WATER, lw=1.4), P.plot([x, x + 8], [y - 0.7, y - 0.7], color=C_WATER, lw=0.75))), 'River / stream')
    row(Ar(C_WOOD), 'Woods / forest')
    row(Ar(C_SCRUB, hatch='....', ec='#8fbf6a'), 'Scrub, bushes')

    def bld(x, y):
        P.add_patch(Rectangle((x, y - 1.3), 8, 2.6, fc=C_BUILT, lw=0))
        for xx in (x + 1, x + 4.2): P.add_patch(Rectangle((xx, y - 0.8), 2, 1.6, fc='#3c3c3c', lw=0))
    row(bld, 'Built-up, buildings')
    row(D(lambda x, y: (P.plot([x, x + 8], [y + 0.7, y + 0.7], color=C_CONT, lw=0.68), P.plot([x, x + 8], [y - 0.7, y - 0.7], color=C_CONT, lw=0.27))), f'Contours {5 * CI} m / {CI} m')

    def cliff(x, y):
        P.plot([x, x + 8], [y + 0.6, y + 0.6], color='black', lw=0.8)
        for xx in np.arange(x + 0.5, x + 8, 1.1): P.plot([xx, xx], [y + 0.6, y - 0.6], color='black', lw=0.5)
    row(cliff, 'Cliff, rock face')
    row(D(lambda x, y: (P.plot(x + 2, y, '^', ms=4.2, color='black'), P.text(x + 4, y, '1066', fontsize=4.5, va='center', fontweight='bold'))), 'Summit, height')
    row(D(lambda x, y: (P.plot(x + 2, y, 'o', ms=1.4, color='black'), P.text(x + 3.2, y, '873', fontsize=4.5, va='center'))), 'Spot height (DEM)')

    def cross(x, y):
        P.plot([x + 2, x + 2], [y - 1.4, y + 1.4], color='black', lw=1.2); P.plot([x + 1.1, x + 2.9], [y + 0.5, y + 0.5], color='black', lw=1.2)
        P.plot([x + 6, x + 6], [y - 1.0, y + 1.0], color='black', lw=0.8); P.plot([x + 5.4, x + 6.6], [y + 0.4, y + 0.4], color='black', lw=0.8)
        P.plot(x + 6, y - 1.0, 'o', ms=1.4, color='black')
    row(cross, 'Large cross / church')

    def mast(x, y):
        P.plot([x + 1, x + 2, x + 3], [y - 1.3, y + 1.3, y - 1.3], color='black', lw=0.8)
        P.plot(x + 6, y, 'o', ms=2.8, mfc='white', mec='black', mew=0.7); P.plot(x + 6, y, 'o', ms=0.9, color='black')
    row(mast, 'Comms mast / tower')

    def hut(x, y):
        P.plot(x + 2, y, 's', ms=3.0, mfc='white', mec='black', mew=0.7); P.plot(x + 2, y + 0.9, '^', ms=2.2, color='black')
        P.plot(x + 6, y, marker=(3, 0, 0), ms=2.6, mfc='white', mec='black', mew=0.5, ls='none')
    row(hut, 'Mountain hut / shelter')
    row(D(lambda x, y: (P.plot(x + 2, y, 'o', ms=2.6, mfc='white', mec=C_WATER, mew=0.8), P.plot(x + 6, y, 'o', ms=2.2, mfc=C_WATER, mec='white', mew=0.3))), 'Spring / drinking water')

    def view(x, y):
        P.plot(x + 2, y, marker=(5, 1, 0), ms=4.0, mfc='white', mec='black', mew=0.5)
        P.plot(x + 6, y, 's', ms=3.0, mfc='none', mec='black', mew=0.6); P.plot(x + 6, y, 'x', ms=2.0, color='black', mew=0.5)
    row(view, 'Viewpoint / ruin')

    def info(x, y):
        P.plot(x + 2, y, 's', ms=2.6, mfc='#f5d000', mec='black', mew=0.5); P.text(x + 2, y, 'i', fontsize=3.6, ha='center', va='center', fontweight='bold')
        P.plot(x + 6, y, marker='$\\pi$', ms=3.6, color='#2d6a1f', ls='none')
    row(info, 'Info board / picnic site')

    def park(x, y):
        P.text(x + 2, y, 'P', fontsize=5.4, fontweight='bold', color='white', ha='center', va='center', bbox=dict(boxstyle='square,pad=0.15', fc='#1f5fbf', ec='none'))
        P.plot(x + 6, y, marker='|', ms=3.5, mew=1.2, color='black', ls='none')
    row(park, 'Parking / gate')
    row(D(lambda x, y: (P.plot([x, x + 8], [y, y], color='black', lw=0.45), P.plot([x + 4, x + 4], [y - 1.3, y + 1.3], color='black', lw=0.45))), '1 km UTM grid line')

    # ------------------------------------------------------------------ north diagram
    clat, clon = G.inv.transform((E0 + E1) / 2, (N0 + N1) / 2)[::-1]
    dec, dchg, year = declination(clat, clon, when=when)
    conv = G.convergence(clat, clon)
    gma = dec - conv
    NX = MX0 + 121
    P.text(NX, 32.4, 'NORTH DIAGRAM', fontsize=6.0, fontweight='bold', va='top')
    bx, by, Lh = NX + 6, 13.0, 15

    def ray(ang, length, **kw):
        a = math.radians(ang); x1, y1 = bx + length * math.sin(a), by + length * math.cos(a)
        P.plot([bx, x1], [by, y1], color='black', **kw); return x1, y1
    sgn = lambda v: 1 if v >= 0 else -1
    xt, yt = ray(-7 * sgn(conv), Lh, lw=0.7); P.plot(xt, yt + 0.9, marker='*', ms=4.2, color='black')
    P.text(xt - 1.2 * sgn(conv), yt + 0.8, 'TN', fontsize=4.8, ha='right' if conv >= 0 else 'left', va='center')
    xg, yg = ray(0, Lh, lw=0.7); P.add_patch(Rectangle((xg - 0.7, yg), 1.4, 1.4, fc='black', lw=0))
    P.text(xg + 1.2, yg + 1.5, 'GN', fontsize=4.8, fontweight='bold', va='center')
    am = 22 * sgn(gma)
    xm, ym = ray(am, Lh, lw=0.7); a = math.radians(am)
    P.add_patch(MPoly([[xm, ym], [xm - 2.4 * math.sin(a) - 0.8 * math.cos(a), ym - 2.4 * math.cos(a) + 0.8 * math.sin(a)],
                       [xm - 2.4 * math.sin(a), ym - 2.4 * math.cos(a)]], closed=True, fc='black', lw=0))
    P.text(xm + 0.8, ym, 'MN', fontsize=4.8, va='bottom')
    P.text(bx + 3.2, by + 3.6, f"GMA {deg_min(abs(gma))}\n{mils(abs(gma)):.0f} mils", fontsize=4.3, va='center')
    ew = 'E' if dec >= 0 else 'W'
    gm = round(mils(abs(gma)))
    add_mag = gma >= 0
    P.text(NX + 16, 28.6, (f"Declination {deg_min(abs(dec))} {ew} ({mils(abs(dec)):.0f} mils)\n"
                          f"WMM2025, {when:%b %Y}, {'+' if dchg >= 0 else '−'}{abs(dchg) * 60:.0f}' /yr\n"
                          f"Grid convergence {deg_min(abs(conv))}\n"
                          f"MAG → GRID: {'+' if add_mag else '−'} {gm} mils\nGRID → MAG: {'−' if add_mag else '+'} {gm} mils\n(angles exaggerated)"),
           fontsize=4.5, va='top', linespacing=1.3)

    # grid reference example: highest named summit in the frame, else the centre
    cand = [p for p in points if p[0] == 'peak' and inframe(p[1], p[2]) and p[3]]
    def ele(p):
        try: return float(p[4])
        except Exception: return -1
    if cand:
        ex = max(cand, key=ele); exn, exe, exnm = ex[3] + (f' ▲{ex[4]}' if ex[4] else ''), ex[1], ex[2]
    else:
        exn, exe, exnm = 'Map centre', (E0 + E1) / 2, (N0 + N1) / 2
    lo_x, la_x = G.inv.transform(exe, exnm)
    mg = mgrs(la_x, lo_x, 5); gz, sq, e5, n5 = mg[:3], mg[3:5], mg[5:10], mg[10:15]
    P.text(NX, 10.4, 'GRID REFERENCE', fontsize=6.0, fontweight='bold', va='top')
    P.text(NX, 7.4, (f"RIGHT then UP. Ruler: 1 mm = {fmt(scale / 1000)}.\n{exn}:  {sq} {e5[:4]} {n5[:4]} (10 m)\nFull: {gz} {sq} {e5} {n5}"),
           fontsize=4.6, va='top', linespacing=1.3)
    P.text(PW - 3.0, MY0, (f"© OpenStreetMap contributors (ODbL), data {osm.timestamp}  ·  Relief: Copernicus DEM GLO-30 © DLR e.V. 2010-2014, "
                           f"© Airbus DS 2014-2018, provided under COPERNICUS by the EU and ESA\nNot an official map; verify on the ground.  "
                           f"PRINT AT 100 % / ACTUAL SIZE on {paper} — check: 1 km grid square = {1e6 / scale:g} mm."),
           fontsize=4.2, rotation=90, rotation_mode='anchor', ha='left', va='bottom', linespacing=1.35, color='#333')

    fig.savefig(out_pdf)
    png = out_pdf[:-4] + '.png'
    fig.savefig(png, dpi=preview_dpi)
    plt.close(fig)
    return dict(pdf=out_pdf, png=png, frame=[E0, E1, N0, N1], corners=L['corners'], declination=dec, gma=gma,
                grid_mag_mils=gm, spots=len(spots), features=len(feats), osm_date=osm.timestamp)
