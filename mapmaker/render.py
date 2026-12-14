"""Render land-navigation map sheets (2-page PDF per sheet: map front + info back, PNG previews)
from OSM + Copernicus DEM."""
import datetime as dt
import math
import re

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.collections import LineCollection
from matplotlib.patches import PathPatch, Polygon as MPoly, Rectangle
from matplotlib.path import Path
from scipy.ndimage import gaussian_filter, maximum_filter
from shapely.geometry import LineString, MultiLineString, box, shape
from shapely.ops import linemerge

from .geo import Grid, declination, deg_min, latin, mgrs, mils

plt.rcParams.update({'font.family': ['Liberation Sans Narrow', 'DejaVu Sans'],
                     'pdf.fonttype': 42, 'hatch.linewidth': 0.35})
PAPER = {'A4': (210, 297), 'A3': (297, 420)}
# front-page margins (mm). All ink stays >= 6 mm from the paper edge: closer and print dialogs switch
# to "fit to page", which shrinks the sheet and breaks the 1 km = N mm scale.
SIDE, BAND, TOP = 13, 17, 11
OVERLAP_MM = 10                       # neighbouring sheets share 1 cm of paper

COLOR = dict(wood='#c4e3a6', scrub='#e3f0d0', scrub_ec='#8fbf6a', orch_ec='#6aa84f', built='#ecdcd2', built_ec='none',
             built_hatch=None, open='#f7f0c4', open_ec='none', cont='#a15c25', water='#1f78c8', water_fill='#a6d4f2',
             water_hatch=None, route='#e0201b', r1='#e8473a', r2='#f6a54a', r3='#ffe680', latlon='#1f5fbf',
             info='#f5d000', picnic='#2d6a1f', park='#1f5fbf', trail='#7a1a10', cp='#c8188c', hl='#b4321e', track='#7b2cbf', shade=1.0, start='#e00000', end='#9b30ff', dot_edge='white',
             grade=('#1a9850', '#91cf60', '#fee08b', '#fc8d59', '#d73027', '#7f0000'),
             sac={1: '#f2c400', 2: '#e2001a', 3: '#e2001a', 4: '#0063b0', 5: '#0063b0', 6: '#0063b0'})
# black & white print: tell areas apart by pattern and lines by width/dash, not by shade alone
MONO = dict(wood='#dcdcdc', scrub='white', scrub_ec='#555', orch_ec='#555', built='white', built_ec='#999',
            built_hatch='////', open='white', open_ec='#999', cont='#8c8c8c', water='#555', water_fill='white',
            water_hatch='-----', route='#808080', r1='#808080', r2='#b4b4b4', r3='#e6e6e6', latlon='#444',
            info='white', picnic='black', park='black', trail='#222', cp='black', hl='black', track='#555', shade=0.6, start='black', end='white', dot_edge='black',
            grade=('#f0f0f0', '#d4d4d4', '#b4b4b4', '#8f8f8f', '#5f5f5f', '#2e2e2e'),
            sac={1: '#e0e0e0', 2: '#8a8a8a', 3: '#8a8a8a', 4: '#3c3c3c', 5: '#3c3c3c', 6: '#3c3c3c'})
HALO = [pe.withStroke(linewidth=1.7, foreground='white')]
HALO_S = [pe.withStroke(linewidth=1.2, foreground='white')]


def short_name(name):
    """Front-page label: names over 15 characters become initials, numbers kept whole ('Vodno Krstovar West 2' -> 'VKW2')."""
    name = name.strip()
    if len(name) <= 15:
        return name.upper()
    return ''.join(w if w.isdigit() else w[0] for w in re.findall(r'\d+|[^\W\d_]+', name)).upper()


def layout(lat, lon, scale=25000, paper='A4', orientation='landscape', col=0, row=0):
    """Sheet geometry: UTM frame (metres) and its corners in lat/lon. Sheet (0, 0) is centred on lat/lon;
    (col, row) is that many sheets east/north of it, overlapping by OVERLAP_MM, always in the base sheet's zone."""
    pw, ph = PAPER[paper]
    if orientation == 'landscape':
        pw, ph = ph, pw
    fw_mm, fh_mm = pw - 2 * SIDE, ph - BAND - TOP
    g = Grid(lat, lon)
    ec, nc = g.fwd.transform(lon, lat)
    w_m, h_m = round(fw_mm * scale / 1000 / 10) * 10, round(fh_mm * scale / 1000 / 10) * 10
    ov = OVERLAP_MM * scale / 1000
    e0 = round((ec - w_m / 2) / 10) * 10 + col * (w_m - ov)
    n0 = round((nc - h_m / 2) / 10) * 10 + row * (h_m - ov)
    corners = [g.inv.transform(e, n) for e, n in ((e0, n0), (e0 + w_m, n0), (e0 + w_m, n0 + h_m), (e0, n0 + h_m))]
    return dict(grid=g, E0=e0, E1=e0 + w_m, N0=n0, N1=n0 + h_m, PW=pw, PH=ph, scale=scale,
                MW=w_m / scale * 1000, MH=h_m / scale * 1000, corners=[[la, lo] for lo, la in corners])


def _polys(g):
    return [g['coordinates']] if g['type'] == 'Polygon' else g['coordinates'] if g['type'] == 'MultiPolygon' else []


def _shade(H, RES, strength=1.0):
    """Hillshade as a dark RGBA overlay (light from the north-west)."""
    dzdx = np.gradient(H, RES, axis=1); dzdy = np.gradient(H, RES, axis=0)
    slope = np.arctan(np.hypot(dzdx, dzdy)); aspect = np.arctan2(-dzdx, dzdy)
    az, alt = math.radians(315), math.radians(45)
    shade = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - math.pi / 2 - aspect)
    rgba = np.zeros(H.shape + (4,)); rgba[..., :3] = 0.18
    rgba[..., 3] = np.clip((0.80 - shade) * 0.42, 0, 0.30) * strength
    return rgba


def _fill(ax, rl, **kw):
    """Polygons (list of ring lists, in map units) as one patch."""
    verts, codes = [], []
    for rings in rl:
        for r in rings:
            verts.append(r); codes.append(np.r_[Path.MOVETO, np.full(len(r) - 2, Path.LINETO), Path.CLOSEPOLY])
    if verts:
        ax.add_patch(PathPatch(Path(np.concatenate(verts), np.concatenate(codes)), **kw))


def _index(A, x0, yc, series, labels, cur, aspect, hl, max_h=6.0, max_w=20.0):
    """Sheet layout diagram in paper mm on axes A, the current sheet filled. Returns its right edge (mm)."""
    cs, rs = [c for c, _ in series], [r for _, r in series]
    nc, nr = max(cs) - min(cs) + 1, max(rs) - min(rs) + 1
    h = min(max_h / nr, max_w / nc / aspect); w = h * aspect
    top = yc + nr * h / 2
    for k, (c, r) in zip(labels, series):
        x, y = x0 + (c - min(cs)) * w, top - (max(rs) - r + 1) * h
        A.add_patch(Rectangle((x, y), w, h, fc=hl if k == cur else 'white', ec='black', lw=0.4))
        if h >= 2.4:
            A.text(x + w / 2, y + h / 2, str(k), fontsize=4, ha='center', va='center', color='white' if k == cur else 'black')
    return x0 + nc * w


def _overview_data(G, frames, osm, dem):
    """Small-scale data for the series overview on the back: relief, woods, water, main roads, places."""
    E0, E1 = min(f[0] for f in frames), max(f[1] for f in frames)
    N0, N1 = min(f[2] for f in frames), max(f[3] for f in frames)
    pad = 0.04 * max(E1 - E0, N1 - N0)
    E0, E1, N0, N1 = E0 - pad, E1 + pad, N0 - pad, N1 + pad
    RES = max(E1 - E0, N1 - N0) / 500
    GE, GN = np.meshgrid(np.arange(E0, E1 + RES, RES), np.arange(N0, N1 + RES, RES))
    lo, la = G.inv.transform(GE.ravel(), GN.ravel())
    H = gaussian_filter(dem.sample(np.asarray(lo), np.asarray(la)).reshape(GE.shape), 1.0)
    d = dict(ext=(E0, E1, N0, N1), H=H, RES=RES, wood=[], scrub=[], water=[], roads=[], rivers=[], places=[])

    def fwd(c):
        a = np.asarray(c, float); x, y = G.fwd.transform(a[:, 0], a[:, 1]); return np.column_stack([x, y])
    lo_c, la_c = G.inv.transform([E0, E1, E0, E1], [N0, N0, N1, N1])
    for f in osm.query(min(lo_c), min(la_c), max(lo_c), max(la_c)):
        p, g = f['properties'], f['geometry']
        if g['type'] in ('Polygon', 'MultiPolygon'):
            k = 'wood' if p.get('landuse') == 'forest' or p.get('natural') == 'wood' else \
                'scrub' if p.get('natural') in ('scrub', 'heath') else \
                'water' if p.get('natural') == 'water' or p.get('landuse') == 'reservoir' else None
            if k: d[k] += [[fwd(r) for r in poly if len(r) > 2] for poly in _polys(g)]
        elif g['type'] == 'LineString':
            if p.get('highway', '').split('_')[0] in ('motorway', 'trunk', 'primary', 'secondary', 'tertiary'):
                d['roads'].append(fwd(g['coordinates']))
            elif p.get('waterway') == 'river':
                d['rivers'].append(fwd(g['coordinates']))
        elif p.get('place') in ('city', 'town', 'village', 'suburb') and p.get('name'):
            e, n = G.fwd.transform(*g['coordinates']); d['places'].append((e, n, latin(p['name'])))
    return d


def _draw_overview(fig, rect, ov, frames, labels, cur, PAL):
    """Series overview: the whole area, every sheet outlined and numbered, the current one highlighted."""
    E0, E1, N0, N1 = ov['ext']
    ax = fig.add_axes(rect); ax.set_xlim(E0, E1); ax.set_ylim(N0, N1)
    ax.set_aspect('equal', adjustable='box', anchor='C'); ax.set_xticks([]); ax.set_yticks([])
    _fill(ax, ov['scrub'], fc=PAL['scrub'], ec=PAL['scrub_ec'], hatch='....', lw=0, zorder=1)
    _fill(ax, ov['wood'], fc=PAL['wood'], lw=0, zorder=1)
    H, R = ov['H'], ov['RES']
    ax.imshow(_shade(H, R, PAL['shade']), origin='lower', zorder=2, interpolation='bilinear',
              extent=(E0 - R / 2, E0 + (H.shape[1] - 0.5) * R, N0 - R / 2, N0 + (H.shape[0] - 0.5) * R))
    _fill(ax, ov['water'], fc=PAL['water_fill'], ec=PAL['water'], lw=0.3, hatch=PAL['water_hatch'], zorder=3)
    if ov['rivers']: ax.add_collection(LineCollection(ov['rivers'], colors=PAL['water'], linewidths=0.8, zorder=3))
    if ov['roads']: ax.add_collection(LineCollection(ov['roads'], colors='#444', linewidths=0.6, zorder=4))
    for e, n, nm in ov['places']:
        if E0 < e < E1 and N0 < n < N1:
            ax.text(e, n, nm, fontsize=4.5, ha='center', va='center', path_effects=HALO_S, zorder=5, clip_on=True)
    for k, (e0, e1, n0, n1) in zip(labels, frames):
        me = k == cur
        if me: ax.add_patch(Rectangle((e0, n0), e1 - e0, n1 - n0, fc=PAL['hl'], alpha=0.18, lw=0, zorder=6))
        ax.add_patch(Rectangle((e0, n0), e1 - e0, n1 - n0, fill=False, ec=PAL['hl'] if me else 'black',
                               lw=2.0 if me else 0.8, zorder=7))
        ax.text((e0 + e1) / 2, (n0 + n1) / 2, str(k), fontsize=16 if me else 12, fontweight='bold', ha='center',
                va='center', color=PAL['hl'] if me else 'black', path_effects=HALO, zorder=8)


def render(lat, lon, osm, dem, out_pdf, scale=25000, paper='A4', orientation='landscape', title=None,
           canopy=5.0, when=None, preview_dpi=130, fields=False, fences=False, mono=False, checkpoints=(),
           sheets=((0, 0),), tracks=(), magnorth=False):
    """Render a series of sheets into one PDF: per sheet front, back, then trail-profile pages (padded to an even
    count for duplex), and a last route-card page if there are 2+ checkpoints. PNG previews: every front (name.png, or name_<sheet no>.png for a series), the first
    back (name_back.png) and the route card (name_route.png).
    tracks: [{'name': str, 'segs': [[[lat, lon], ...], ...]}, ...]"""
    sheets = sorted({(int(c), int(r)) for c, r in sheets}, key=lambda s: (-s[1], s[0]))   # north->south, west->east
    labels = sheet_numbers(sheets)
    Ls = [layout(lat, lon, scale, paper, orientation, c, r) for c, r in sheets]
    frames = [(L['E0'], L['E1'], L['N0'], L['N1']) for L in Ls]
    G = Ls[0]['grid']
    ov = _overview_data(G, frames, osm, dem) if len(sheets) > 1 else None     # same for every back page
    has_card = len(checkpoints) >= 2
    PAL = MONO if mono else COLOR
    trails = _trail_data(G, frames, osm, dem, tracks)
    per_sheet = []          # trails drawn on each sheet's profile page(s): your tracks, marked routes, named paths
    for i in range(len(Ls)):
        on = sorted((t for t in trails if t['inside'][i].sum() * STEP_M >= (1 if t['kind'] == 'your track' else 500)),
                    key=lambda t: (KINDS.index(t['kind']), -t['inside'][i].sum()))
        per_sheet.append(on[:2 * TRAILS_PER_PAGE[Ls[i]['PW'] > Ls[i]['PH']]])
    # pages per sheet: front, back, profile pages, padded to an even count so double-sided printing stays aligned
    tp = [math.ceil(len(on) / TRAILS_PER_PAGE[L['PW'] > L['PH']]) for on, L in zip(per_sheet, Ls)]
    tp = [n + n % 2 for n in tp]
    starts = list(np.cumsum([1] + [2 + n for n in tp])[:-1])
    total = sum(2 + n for n in tp) + has_card
    base = out_pdf[:-4]
    pngs, first, route_png, trails_png = [], None, None, None
    with PdfPages(out_pdf) as pdf:
        for i, (L, lab) in enumerate(zip(Ls, labels), 1):
            front, back, info = _sheet(L, lat, lon, osm, dem, title, canopy, when or dt.date.today(), fields, fences,
                                       mono, checkpoints, paper, lab, sheets, frames, ov, page_no=int(starts[i - 1]),
                                       trail_pages=tp[i - 1], total_pages=total, labels=labels, tracks=tracks,
                                       magnorth=magnorth, has_card=has_card, trail_marks=_marks(per_sheet[i - 1], i - 1))
            pdf.savefig(front); pdf.savefig(back)
            pngs.append(f'{base}.png' if len(sheets) == 1 else f'{base}_{lab}.png')
            front.savefig(pngs[-1], dpi=preview_dpi)
            if i == 1:
                back.savefig(base + '_back.png', dpi=preview_dpi)
            plt.close(front); plt.close(back)
            first = first or dict(info, corners=L['corners'], frame=list(frames[0]))
            k = TRAILS_PER_PAGE[L['PW'] > L['PH']]
            for j in range(tp[i - 1]):
                chunk = per_sheet[i - 1][j * k:(j + 1) * k]
                fig = _trail_page(L, title, lab, i - 1, labels, chunk, PAL, j + 1, j * k + 1)
                pdf.savefig(fig)
                if chunk and not trails_png:
                    trails_png = base + '_trails.png'; fig.savefig(trails_png, dpi=preview_dpi)
                plt.close(fig)
        if has_card:
            card = _route_card(Ls[0], title, dem, checkpoints, first['gma'], PAL)
            pdf.savefig(card); route_png = base + '_route.png'
            card.savefig(route_png, dpi=preview_dpi); plt.close(card)
    cps = []          # answer key for the whole series, numbered as the user placed them
    for k, (la, lo) in enumerate(checkpoints[:30], 1):
        e, n = G.fwd.transform(lo, la)
        on = [lab for lab, (e0, e1, n0, n1) in zip(labels, frames) if e0 <= e <= e1 and n0 <= n <= n1]
        if on:
            m = mgrs(la, lo, 5)
            cps.append(dict(n=k, ref=f'{m[3:5]} {m[5:9]} {m[10:14]}', sheets=on))
    return dict(first, pdf=out_pdf, png=pngs[0], pngs=pngs, back_png=base + '_back.png', route_png=route_png,
                trails_png=trails_png, trails_sac=any(t['sac'].any() for t in trails), pages=total, sheets=len(sheets), checkpoints=cps)


def sheet_numbers(sheets):
    """Sheet numbers like reading a matrix: 1..n along the top row, n+1.. on the next; empty grid spots keep
    their number (so a sheet's number only depends on where it sits in the grid's bounding box)."""
    c0, r1 = min(c for c, _ in sheets), max(r for _, r in sheets)
    ncols = max(c for c, _ in sheets) - c0 + 1
    return [(r1 - r) * ncols + (c - c0) + 1 for c, r in sheets]


STEP_M = 20                                     # trail profile sample spacing (m)
# Gradient bands for hiking (% steepness, up or down). There is no formal standard: cycling bands stop near 15 %,
# which would paint every mountain path the top colour. Labelled on every trail page.
GRADE_BANDS = (5, 10, 15, 20, 30)
GRADE_LABELS = ('< 5 %', '5–10 %', '10–15 %', '15–20 %', '20–30 %', '> 30 %')
# SAC hiking scale (Swiss Alpine Club), as tagged in OSM sac_scale
SAC = {'strolling': 1, 'hiking': 1, 'mountain_hiking': 2, 'demanding_mountain_hiking': 3, 'alpine_hiking': 4,
       'demanding_alpine_hiking': 5, 'difficult_alpine_hiking': 6}


def hike_time(km, up, down):
    """Hours by DIN 33466 (German Alpine Club standard): 4 km/h on the flat, 300 m/h up, 500 m/h down;
    the larger of the flat and the up/down time, plus half the smaller. Breaks not included."""
    h, v = km / 4, up / 300 + down / 500
    return max(h, v) + min(h, v) / 2


def fmt_h(hours):
    h, m = divmod(round(hours * 60), 60)
    return f'{h} h {m:02d}' if h else f'{m} min'

KINDS = ('your track', 'marked route', 'path')  # order on the trail pages
TRAILS_PER_PAGE = {False: 4, True: 3}           # portrait, landscape


def _chain(parts):
    """Order line pieces into one walk: start at the westmost end, then always the nearest next piece."""
    if not parts:
        return []
    parts = list(parts)
    cur = parts.pop(min(range(len(parts)), key=lambda k: min(parts[k][0, 0], parts[k][-1, 0])))
    out = [cur if cur[0, 0] <= cur[-1, 0] else cur[::-1]]
    while parts:
        end = out[-1][-1]
        k, rev = min(((k, r) for k in range(len(parts)) for r in (False, True)),
                     key=lambda kr: np.hypot(*((parts[kr[0]][-1] if kr[1] else parts[kr[0]][0]) - end)))
        nxt = parts.pop(k); out.append(nxt[::-1] if rev else nxt)
    return out


def _trail_data(G, frames, osm, dem, tracks):
    """Every trail in the series area, resampled every STEP_M m: height (smoothed over ~100 m), gradient, SAC grade,
    faint-trail / steps flags and the sheets each sample lies on. Trails: your GPS tracks (whole), OSM marked hiking
    routes and named paths (clipped to the area, 500 m margin)."""
    import shapely
    from scipy.ndimage import uniform_filter1d
    E0, E1 = min(f[0] for f in frames) - 500, max(f[1] for f in frames) + 500
    N0, N1 = min(f[2] for f in frames) - 500, max(f[3] for f in frames) + 500

    def fwd(c):
        a = np.asarray(c, float); x, y = G.fwd.transform(a[:, 0], a[:, 1]); return np.column_stack([x, y])
    groups = {}             # (kind, key) -> (name, [xy arrays], clip to area?)
    tagged, tags = [], []   # OSM ways carrying difficulty info: (sac grade, faint, steps)
    for k, t in enumerate(tracks):
        groups[('your track', k)] = (t.get('name') or f'Track {k + 1}',
                                     [fwd([(lo, la) for la, lo in sg]) for sg in t['segs'] if len(sg) > 1], False)
    lo_c, la_c = G.inv.transform([E0, E1, E0, E1], [N0, N0, N1, N1])
    for f in osm.query(min(lo_c), min(la_c), max(lo_c), max(la_c)):
        p, g = f['properties'], f['geometry']
        if g['type'] != 'LineString':
            continue
        keys = [('marked route', latin(r.get('name') or r.get('ref'))) for r in p.get('_routes') or []
                if r.get('route') in ('hiking', 'foot') and (r.get('name') or r.get('ref'))]
        if p.get('highway') in ('path', 'track', 'bridleway') and p.get('name'):
            keys.append(('path', latin(p['name'])))
        tech = (SAC.get(p.get('sac_scale'), 0), p.get('trail_visibility') in ('bad', 'horrible', 'no'),
                p.get('highway') == 'steps')
        if keys or any(tech):
            xy = fwd(g['coordinates'])
            for key in keys:
                groups.setdefault(key, (key[1], [], True))[1].append(xy)
            if any(tech):
                tagged.append(LineString(xy)); tags.append(tech)
    tree, tags = (shapely.STRtree(tagged), np.array(tags, int)) if tagged else (None, None)
    area = box(E0, N0, E1, N1)
    out = []
    for (kind, _), (name, lines, clip) in groups.items():
        pieces = [np.asarray(l) for l in lines if len(l) > 1]
        if clip and pieces:     # OSM ways -> joined runs inside the area, in walking order
            geom = linemerge(MultiLineString([LineString(l) for l in pieces])).intersection(area)
            pieces = _chain([np.asarray(gm.coords) for gm in getattr(geom, 'geoms', [geom])
                             if gm.geom_type == 'LineString' and gm.length > 0])
        if not pieces:
            continue
        E, N, D, dist = [], [], [], 0.0
        for pc in pieces:       # NaN between pieces: no line drawn across a gap
            cum = np.r_[0, np.cumsum(np.hypot(*np.diff(pc, axis=0).T))]
            s_ = np.arange(0, cum[-1] + 1e-9, STEP_M) if cum[-1] > 0 else np.array([0.0])
            E += list(np.interp(s_, cum, pc[:, 0])) + [np.nan]; N += list(np.interp(s_, cum, pc[:, 1])) + [np.nan]
            D += list(dist + s_) + [np.nan]; dist += cum[-1]
        E, N, D = np.array(E), np.array(N), np.array(D)
        ok = ~np.isnan(E)
        H = np.full(E.shape, np.nan)
        lo, la = G.inv.transform(E[ok], N[ok]); H[ok] = dem.sample(np.asarray(lo), np.asarray(la))
        for run in np.split(np.arange(len(H)), np.flatnonzero(~ok) + 1):     # smooth each piece on its own
            run = run[ok[run]]
            if len(run) > 2: H[run] = uniform_filter1d(H[run], 5, mode='nearest')   # 30 m DEM noise -> ~100 m
        grade = np.full(len(H), np.nan)       # % of interval i -> i+1, unsigned, averaged over ~100 m
        grade[:-1] = np.abs(np.diff(H)) / STEP_M * 100
        g_ok = ~np.isnan(grade)
        for run in np.split(np.arange(len(grade)), np.flatnonzero(~g_ok) + 1):
            run = run[g_ok[run]]
            if len(run) > 2: grade[run] = uniform_filter1d(grade[run], 5, mode='nearest')
        sac, faint, steps = (np.zeros(len(H), int) for _ in range(3))
        if tree is not None and ok.any():     # nearest difficulty-tagged way within 15 m (GPS error) of each sample
            src, hit = tree.query_nearest(shapely.points(E[ok], N[ok]), max_distance=15)
            at = np.flatnonzero(ok)[src]
            np.maximum.at(sac, at, tags[hit, 0]); np.maximum.at(faint, at, tags[hit, 1]); np.maximum.at(steps, at, tags[hit, 2])
        inside = np.array([ok & (E >= e0) & (E <= e1) & (N >= n0) & (N <= n1) for e0, e1, n0, n1 in frames])
        if inside.any():
            out.append(dict(name=name, kind=kind, E=E, N=N, D=D / 1000, H=H, grade=grade, sac=sac, faint=faint, steps=steps,
                            inside=inside, km=dist / 1000))
    return out


def _stats(t, m):
    """km, climb, descent over the intervals whose both ends are in mask m."""
    both = m[:-1] & m[1:]
    dh = np.diff(t['H'])[both]; dh = dh[~np.isnan(dh)]
    return both.sum() * STEP_M / 1000, dh[dh > 0].sum(), abs(dh[dh < 0].sum())


def _marks(trails, idx):
    """Profile number, where each trail enters and leaves sheet idx (its first and last sample on the sheet,
    overlap strips included): [(no, (E, N) start, (E, N) end), ...]."""
    out = []
    for no, t in enumerate(trails, 1):
        on = np.flatnonzero(t['inside'][idx])
        out.append((no, (t['E'][on[0]], t['N'][on[0]]), (t['E'][on[-1]], t['N'][on[-1]])))
    return out


def _dot(ax, x, y, key, PAL, ms, no=None, dx=0, dy=0, fs=5.5, **kw):
    """Trail start / end dot, with its profile number."""
    ax.plot(x, y, 'o', ms=ms, color=PAL[key], mec=PAL['dot_edge'] if key == 'start' else ('white' if PAL['end'] != 'white' else 'black'),
            mew=0.7, **kw)
    if no is not None:
        ax.text(x + dx, y + dy, str(no), fontsize=fs, fontweight='bold', color='black' if PAL['end'] == 'white' else PAL[key],
                ha='left', va='bottom', path_effects=[pe.withStroke(linewidth=1.6, foreground='white')], **kw)


def _trail_page(L, title, label, idx, labels, trails, PAL, k, no0=1):
    """Height profile of each trail on sheet `label`, filled by gradient band. Line: solid on this sheet, dotted on
    another sheet of the set (number shown), dashed off the map. Strip under it: SAC grade from OSM, hatched where
    the trail is faint. No trails: a blank page that keeps duplex printing aligned."""
    PW, PH = L['PW'], L['PH']
    MM = 1 / 25.4
    fig = plt.figure(figsize=(PW * MM, PH * MM))
    A = fig.add_axes([0, 0, 1, 1]); A.set_axis_off(); A.set_xlim(0, PW); A.set_ylim(0, PH)
    if not trails:
        A.text(PW / 2, PH / 2, 'Intentionally blank (keeps double-sided printing aligned).', fontsize=7, ha='center', color='#888')
        return fig
    X0, y = 14, PH - 12
    A.text(X0, y, f'TRAILS ON SHEET {label}' + (f'  ({k})' if k > 1 else '') + f'  ·  {(title or "Map").strip().upper()}',
           fontsize=13, fontweight='bold', va='top')
    # key
    y -= 10.5
    A.text(X0, y, 'Gradient (up or down):', fontsize=6, va='center')
    for i, (c, lab) in enumerate(zip(PAL['grade'], GRADE_LABELS)):
        x = X0 + 27 + i * 20
        A.add_patch(Rectangle((x, y - 1.3), 5, 2.6, fc=c, ec='#666', lw=0.3)); A.text(x + 6, y, lab, fontsize=5.6, va='center')
    _dot(A, X0 + 151, y, 'start', PAL, 4); _dot(A, X0 + 155, y, 'end', PAL, 4)
    A.text(X0 + 157.5, y, 'start / end on this sheet, numbered on the map' if PW > PH else 'start / end on sheet',
           fontsize=5.6, va='center')
    y -= 5
    x = X0
    for ls, lab in (('-', 'this sheet'), ((0, (1, 1.5)), 'on sheet N (number shown)'), ((0, (3, 1.5)), 'off the map')):
        A.plot([x, x + 8], [y, y], color='#222', lw=1.0, ls=ls); A.text(x + 9.5, y, lab, fontsize=5.6, va='center')
        x += 12 + len(lab) * 1.15
    A.text(x + 4, y, 'SAC difficulty:', fontsize=5.6, va='center'); x += 20
    for g, lab in ((1, 'T1'), (2, 'T2–T3'), (4, 'T4–T6')):
        A.add_patch(Rectangle((x, y - 1.3), 5, 2.6, fc=PAL['sac'][g], ec='#666', lw=0.3)); A.text(x + 6, y, lab, fontsize=5.6, va='center')
        x += 16
    A.add_patch(Rectangle((x, y - 1.3), 5, 2.6, fc='white', ec='#333', lw=0.3, hatch='////')); A.text(x + 6, y, 'faint trail', fontsize=5.6, va='center')
    y -= 5
    A.text(X0, y, 'Time: DIN 33466 (4 km/h flat, 300 m/h up, 500 m/h down, no breaks).  Heights: 30 m elevation model, '
                  'smoothed over ~100 m, so short steep steps don\'t show.', fontsize=5.6, va='center', color='#333')
    y -= 9
    ph, gap = (30, 18) if PH > PW else (26, 17)
    for no, t in enumerate(trails, no0):
        D, H, ins = t['D'], t['H'], t['inside'][idx]
        valid = ~np.isnan(H)
        code = np.full(len(H), -1); code[~ins & valid] = 0          # per sample: other sheet it is on, 0 = off map
        for j in reversed(range(len(labels))):                       # reversed: the first sheet wins in overlaps
            if j != idx: code[~ins & t['inside'][j]] = labels[j]
        km_a, up_a, dn_a = _stats(t, valid)
        km_s, up_s, dn_s = _stats(t, ins)
        tech = []
        if t['sac'].max(): tech.append(f"max T{t['sac'].max()}")
        if t['faint'].any(): tech.append(f"faint trail {t['faint'].sum() * STEP_M / 1000:.1f} km")
        if t['steps'].any(): tech.append(f"steps {t['steps'].sum() * STEP_M:.0f} m")
        A.text(X0, y, (f"{no}.  {t['name'][:40]}  ({t['kind']})  ·  {t['km']:.1f} km  ↑ {up_a:.0f} m  ↓ {dn_a:.0f} m  ·  "
                       f"≈ {fmt_h(hike_time(t['km'], up_a, dn_a))}  (reverse {fmt_h(hike_time(t['km'], dn_a, up_a))})"),
               fontsize=6.8, fontweight='bold', va='bottom')
        A.text(X0, y - 0.6, (f"On this sheet {km_s:.1f} km  ↑ {up_s:.0f} m  ↓ {dn_s:.0f} m  ≈ {fmt_h(hike_time(km_s, up_s, dn_s))}"
                             f"  ·  technical: {', '.join(tech) if tech else 'no OSM difficulty data'}"),
               fontsize=5.8, va='top', color='#333')
        top = y - 4.5
        ax = fig.add_axes([(X0 + 8) / PW, (top - ph) / PH, (PW - 2 * X0 - 8) / PW, ph / PH])
        rng = max(np.nanmax(H) - np.nanmin(H), 30)
        base, s0, s1 = np.nanmin(H) - 0.05 * rng, np.nanmin(H) - 0.22 * rng, np.nanmin(H) - 0.08 * rng
        band = np.digitize(np.nan_to_num(t['grade']), GRADE_BANDS)
        right = lambda m: m | np.r_[False, m[:-1]]                  # interval i spans samples i and i+1
        for b, c in enumerate(PAL['grade']):
            for where, alpha in ((code == -1, 1.0), (code > 0, 0.45), (code == 0, 0.25)):
                m = right((band == b) & where & valid)
                if m.any(): ax.fill_between(D, H, base, where=m, color=c, alpha=alpha, lw=0, interpolate=False)
        segs = np.stack([np.c_[D[:-1], H[:-1]], np.c_[D[1:], H[1:]]], axis=1)
        okseg = valid[:-1] & valid[1:]
        for where, ls, c in ((code == -1, '-', '#222222'), (code > 0, (0, (1, 1.5)), '#444444'), (code == 0, (0, (3, 1.5)), '#666666')):
            m = okseg & where[:-1]
            if m.any(): ax.add_collection(LineCollection(segs[m], colors=c, linewidths=1.0, linestyles=ls))
        for run in np.split(np.arange(len(code)), np.flatnonzero(np.diff(code)) + 1):
            if code[run[0]] < 0 or len(run) < max(5, 0.03 * valid.sum()):
                continue
            a, b = D[run[0]], np.nanmax(D[run[0]:run[-1] + 2])      # +1: up to where the next stretch starts
            for x in (a, b):
                if 0 < x < np.nanmax(D): ax.axvline(x, color='#444444', lw=0.6, zorder=3)
            ya = np.nanmax(H) + 0.07 * rng
            ax.annotate('', (a, ya), (b, ya), arrowprops=dict(arrowstyle='<->', lw=0.6, color='#444444', shrinkA=0, shrinkB=0))
            ax.text((a + b) / 2, ya, f'sheet {code[run[0]]}' if code[run[0]] else 'off map', fontsize=5.5,
                    ha='center', va='center', color='#222', bbox=dict(fc='white', ec='none', pad=0.6))
        # technical strip
        dmax = max(np.nanmax(D), 0.01)
        ax.add_patch(Rectangle((0, s0), dmax, s1 - s0, fc='white', ec='#bbbbbb', lw=0.3))
        for arr, draw in ((t['sac'], 'sac'), (t['faint'], 'faint'), (t['steps'], 'steps')):
            for run in np.split(np.arange(len(arr)), np.flatnonzero(np.diff(arr)) + 1):
                g = arr[run[0]]
                if not g or not valid[run[0]]: continue
                x0_, x1_ = D[run[0]], np.nanmax(D[run[0]:run[-1] + 2])    # +1: to the next sample, unless a gap
                if draw == 'sac':
                    ax.add_patch(Rectangle((x0_, s0), x1_ - x0_, s1 - s0, fc=PAL['sac'][g], lw=0))
                    if x1_ - x0_ > 0.035 * dmax:
                        ax.text((x0_ + x1_) / 2, (s0 + s1) / 2, f'T{g}', fontsize=5, ha='center', va='center',
                                color='black' if g == 1 else 'white', fontweight='bold')
                elif draw == 'faint':
                    ax.add_patch(Rectangle((x0_, s0), x1_ - x0_, s1 - s0, fill=False, ec='#333333', lw=0, hatch='////'))
                elif x1_ - x0_ > 0.035 * dmax:
                    ax.text((x0_ + x1_) / 2, s1, 'steps', fontsize=4.5, ha='center', va='bottom', color='#333')
        on = np.flatnonzero(ins)                                     # same points as the numbered dots on the map
        _dot(ax, D[on[-1]], H[on[-1]], 'end', PAL, 4.5, zorder=6, clip_on=False)
        _dot(ax, D[on[0]], H[on[0]], 'start', PAL, 4.5, zorder=6, clip_on=False)
        ax.set_xlim(0, dmax); ax.set_ylim(s0 - 0.03 * rng, np.nanmax(H) + 0.14 * rng)
        ax.set_yticks([v for v in ax.get_yticks() if base <= v <= np.nanmax(H) + 0.1 * rng])
        ax.tick_params(labelsize=5.5, length=2, width=0.4)
        ax.set_xlabel('km', fontsize=5.5, labelpad=1); ax.set_ylabel('m', fontsize=5.5, labelpad=2, rotation=0, va='center')
        ax.grid(lw=0.3, color='#cccccc')
        for sp in ax.spines.values(): sp.set_linewidth(0.4)
        y = top - ph - gap
    return fig


def _route_card(L, title, dem, checkpoints, gma, PAL):
    """Last PDF page: route card for the checkpoint legs."""
    G, PW, PH = L['grid'], L['PW'], L['PH']
    MM = 1 / 25.4
    fig = plt.figure(figsize=(PW * MM, PH * MM))
    A = fig.add_axes([0, 0, 1, 1]); A.set_axis_off(); A.set_xlim(0, PW); A.set_ylim(0, PH)
    X0, y = 14, PH - 12
    A.text(X0, y, f'ROUTE CARD  ·  {(title or "Map").strip().upper()}', fontsize=13, fontweight='bold', va='top')
    y -= 10

    def height(e, n):
        lo, la = G.inv.transform(np.atleast_1d(e), np.atleast_1d(n))
        return dem.sample(np.asarray(lo, float), np.asarray(la, float))

    def ref(la, lo):
        m = mgrs(la, lo, 5); return f'{m[3:5]} {m[5:9]} {m[10:14]}'
    gma_m = gma * 6400 / 360
    cps = list(checkpoints[:30])
    if len(cps) >= 2:
        xy = [G.fwd.transform(lo, la) for la, lo in cps]
        A.text(X0, y, (f"Bearings in NATO mils (6400 = 360°).  MAG = GRID {'−' if gma_m >= 0 else '+'} {abs(gma_m):.0f} mils.  "
                       f"Heights and climb from the 30 m elevation model (± ~10 m).  Distances on the grid, straight line."),
               fontsize=6, va='top', color='#333')
        y -= 7
        cols = [0, 11, 22, 54, 72, 92, 110, 128, 156]
        head = ['Leg', 'To', 'Grid ref (8-fig)', 'Height', 'Distance', 'Grid brg', 'Mag brg', 'Climb ↑ / ↓', 'Time*']
        for x, s in zip(cols, head):
            A.text(X0 + x, y, s, fontsize=6.5, fontweight='bold', va='top')
        y -= 4.5
        A.plot([X0, PW - X0], [y + 0.8, y + 0.8], color='black', lw=0.4)
        h0 = height(*xy[0])[0]
        cells = ['start', 'CP1', ref(*cps[0]), f'{h0:.0f} m', '', '', '', '', '']
        for x, s in zip(cols, cells): A.text(X0 + x, y, s, fontsize=6.5, va='top')
        total = up_t = dn_t = 0.0
        for i in range(1, len(cps)):
            y -= 4.2
            (e0, n0), (e1, n1) = xy[i - 1], xy[i]
            d = math.hypot(e1 - e0, n1 - n0)
            brg = (math.degrees(math.atan2(e1 - e0, n1 - n0)) % 360) * 6400 / 360
            k = max(2, int(d // 10) + 1)
            hs = height(np.linspace(e0, e1, k), np.linspace(n0, n1, k)); dh = np.diff(hs)
            up, dn = dh[dh > 0].sum(), -dh[dh < 0].sum()
            total += d; up_t += up; dn_t += dn
            cells = [f'{i}', f'CP{i + 1}', ref(*cps[i]), f'{hs[-1]:.0f} m', f'{d:,.0f} m'.replace(',', ' '),
                     f'{brg:04.0f}', f'{(brg - gma_m) % 6400:04.0f}', f'{up:.0f} / {dn:.0f} m',
                     fmt_h(hike_time(d / 1000, up, dn))]
            for x, s in zip(cols, cells): A.text(X0 + x, y, s, fontsize=6.5, va='top')
        y -= 4.5
        A.plot([X0, PW - X0], [y + 0.8, y + 0.8], color='black', lw=0.4)
        A.text(X0, y, (f'Total {total / 1000:.2f} km straight-line  ·  climb {up_t:.0f} m  ·  descent {dn_t:.0f} m  ·  '
                       f'≈ {fmt_h(hike_time(total / 1000, up_t, dn_t))}'), fontsize=6.5, fontweight='bold', va='top')
        A.text(X0, y - 4.5, '* Time: DIN 33466 (4 km/h flat, 300 m/h up, 500 m/h down), straight line, no breaks: '
                            'cross-country will be slower.', fontsize=5.6, va='top', color='#333')
        y -= 12

    return fig


def _sheet(L, lat, lon, osm, dem, title, canopy, when, fields, fences, mono, checkpoints, paper, sheet_no, series,
           frames, ov, page_no=1, trail_pages=0, total_pages=2, labels=(1,), tracks=(), magnorth=False, has_card=False, trail_marks=()):
    n_sheets = len(series)
    PAL = MONO if mono else COLOR
    C_WOOD, C_SCRUB, C_BUILT, C_CONT, C_WATER = PAL['wood'], PAL['scrub'], PAL['built'], PAL['cont'], PAL['water']
    G = L['grid']; E0, E1, N0, N1 = L['E0'], L['E1'], L['N0'], L['N1']
    PW, PH, MW, MH, scale = L['PW'], L['PH'], L['MW'], L['MH'], L['scale']
    K = scale / 25000                       # symbol offsets below were designed in metres at 1:25 000
    RES = max(4.0, scale / 2500)
    CI = 10 if scale <= 30000 else 20
    MX0, MY0 = (PW - MW) / 2, BAND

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
    layers = {k: [] for k in ('forest', 'scrub', 'orchard', 'builtup', 'cemetery', 'water', 'building', 'rock', 'open')}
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
            elif fields and (lu in ('farmland', 'meadow', 'grass') or nat == 'grassland'): k = 'open'
            if fences and p.get('barrier') in ('fence', 'wall'):     # closed fences come in as polygons
                for poly in _polys(g): addl(p['barrier'], fwd(poly[0]))
            if k:
                for poly in _polys(g):
                    rings = [fwd(r) for r in poly if len(r) > 2]
                    if rings and FR.intersects(box(*rings[0].min(0), *rings[0].max(0))):
                        layers[k].append(rings)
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
            elif fences and p.get('barrier') in ('fence', 'wall'): addl(p['barrier'], xy)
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

    # ------------------------------------------------------------------ front: map
    MM = 1 / 25.4
    fig = plt.figure(figsize=(PW * MM, PH * MM))
    P = fig.add_axes([0, 0, 1, 1]); P.set_axis_off(); P.set_xlim(0, PW); P.set_ylim(0, PH)
    ax = fig.add_axes([MX0 / PW, MY0 / PH, MW / PW, MH / PH])
    ax.set_xlim(E0, E1); ax.set_ylim(N0, N1); ax.set_aspect('equal'); ax.set_axis_off()

    def fill(rl, fc, ec='none', lw=0, hatch=None, z=1):
        _fill(ax, rl, fc=fc, ec=ec, lw=lw, hatch=hatch, zorder=z)

    fill(layers['open'], PAL['open'], ec=PAL['open_ec'], lw=0.25, z=0.9)
    fill(layers['builtup'], C_BUILT, ec=PAL['built_ec'], hatch=PAL['built_hatch'], z=1)
    fill(layers['rock'], '#eeeeee', ec='#777', hatch='..', z=1)
    fill(layers['scrub'], C_SCRUB, ec=PAL['scrub_ec'], hatch='....', z=2)
    fill(layers['orchard'], C_SCRUB, ec=PAL['orch_ec'], hatch='oo', z=2)
    fill(layers['forest'], C_WOOD, z=3)
    fill(layers['cemetery'], 'none', ec='#555', hatch='++', z=3)

    ax.imshow(_shade(H, RES, PAL['shade']), origin='lower', extent=(ge[0] - RES / 2, ge[-1] + RES / 2, gn[0] - RES / 2, gn[-1] + RES / 2),
              zorder=4, interpolation='bilinear')
    fill(layers['water'], PAL['water_fill'], ec=C_WATER, lw=0.35, hatch=PAL['water_hatch'], z=5)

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
    lc(lines.get('marked'), colors=PAL['route'], linewidths=2.6, alpha=0.55, zorder=8.5)
    for t in tracks:        # your GPS tracks: a see-through band, so the trail under it stays readable
        segs = [fwd([(lo, la) for la, lo in sg]) for sg in t['segs'] if len(sg) > 1]
        if mono: lc(segs, colors=PAL['track'], linewidths=1.8, alpha=0.75, linestyles=[(0, (3, 1.5))], zorder=8.6)
        else: lc(segs, colors=PAL['track'], linewidths=2.2, alpha=0.6, zorder=8.6)
    roads = [('r4', 1.7, 1.0, 'white'), ('r3', 2.2, 1.45, PAL['r3']), ('r2', 2.6, 1.85, PAL['r2']), ('r1', 3.0, 2.2, PAL['r1'])]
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
    show_fence = fences and scale <= 30000      # most fences are town yards: clutter at smaller scales
    if show_fence:
        lc(lines.get('wall'), colors='#333', linewidths=1.0, zorder=10.5)
        for seg in lines.get('fence', []):
            ax.plot(seg[:, 0], seg[:, 1], color='black', lw=0.4, zorder=10.5)
            ticks_along(seg, 1.6 * scale / 1000, 0.3 * scale / 1000, True, color='black', lw=0.4, zorder=10.5)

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
                ax.plot(e, n, 's', ms=2.6, mfc=PAL['info'], mec='black', mew=0.5, zorder=14)
                ax.text(e, n, 'i', fontsize=3.6, ha='center', va='center', fontweight='bold', zorder=14.5)
            elif k == 'picnic': ax.plot(e, n, marker='$\\pi$', ms=3.6, color=PAL['picnic'], zorder=14)
            elif k == 'parking':
                ax.text(e, n, 'P', fontsize=5.4, fontweight='bold', color='white', ha='center', va='center', zorder=14,
                        bbox=dict(boxstyle='square,pad=0.15', fc=PAL['park'], ec='none'))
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
            ax.text(mid.x, mid.y, nm, fontsize=4.9, style='italic', color=PAL['trail'], rotation=ang, rotation_mode='anchor',
                    ha='center', va='bottom', path_effects=HALO_S, zorder=15.5)
    for k, (la, lo) in enumerate(checkpoints[:30], 1):     # numbered as placed, so the answer key matches
        e, n = G.fwd.transform(lo, la)
        if not inframe(e, n): continue
        ax.plot(e, n, 'o', ms=17, mfc='none', mec=PAL['cp'], mew=1.0, zorder=18)      # ~6 mm ring at any scale
        ax.plot(e, n, 'o', ms=1.2, color=PAL['cp'], zorder=18)
        ax.text(e + 3.4 * scale / 1000, n + 2.2 * scale / 1000, str(k), fontsize=8, fontweight='bold', color=PAL['cp'],
                path_effects=HALO, zorder=18)
    for no, a, b in trail_marks:                    # where each profile on the trail pages enters / leaves this sheet
        for (e, n), key in ((b, 'end'), (a, 'start')):
            _dot(ax, e, n, key, PAL, 4, no, dx=1.2 * scale / 1000, dy=0.6 * scale / 1000, zorder=17.5)
    ax.add_patch(Rectangle((E0, N0), E1 - E0, N1 - N0, fill=False, lw=1.0, ec='black', zorder=20, clip_on=False))

    tick_min = 0.5 if scale <= 15000 else 1.0 if scale <= 30000 else 2.0

    def dms(v, h):
        d = int(abs(v)); m = (abs(v) - d) * 60
        return f"{d}°{m:04.1f}'{h}"
    lo_a, la_a = G.inv.transform([E0, E1, E0, E1], [N0, N0, N1, N1])
    for m in np.arange(math.ceil(min(lo_a) * 60 / tick_min), math.floor(max(lo_a) * 60 / tick_min) + 1) * tick_min:
        es = np.linspace(E0, E1, 4000); lo_e, _ = G.inv.transform(es, np.full_like(es, N0)); i = np.argmin(abs(lo_e - m / 60))
        if abs(lo_e[i] - m / 60) > 2e-5: continue
        ax.plot([es[i]] * 2, [N0, N0 + 25 * K * 2.5], color=PAL['latlon'], lw=0.6, zorder=17)
        ax.plot([es[i]] * 2, [N1, N1 - 25 * K * 2.5], color=PAL['latlon'], lw=0.6, zorder=17)
        ax.text(es[i], N0 + 30 * K * 2.5, dms(m / 60, 'E' if m >= 0 else 'W'), fontsize=4.3, ha='center', va='bottom', color=PAL['latlon'], path_effects=HALO_S, zorder=17)
    for m in np.arange(math.ceil(min(la_a) * 60 / tick_min), math.floor(max(la_a) * 60 / tick_min) + 1) * tick_min:
        ns = np.linspace(N0, N1, 4000); _, la_e = G.inv.transform(np.full_like(ns, E0), ns); i = np.argmin(abs(la_e - m / 60))
        if abs(la_e[i] - m / 60) > 2e-5: continue
        ax.plot([E0, E0 + 25 * K * 2.5], [ns[i]] * 2, color=PAL['latlon'], lw=0.6, zorder=17)
        ax.plot([E1, E1 - 25 * K * 2.5], [ns[i]] * 2, color=PAL['latlon'], lw=0.6, zorder=17)
        ax.text(E0 + 30 * K * 2.5, ns[i], dms(m / 60, 'N' if m >= 0 else 'S'), fontsize=4.3, ha='left', va='center', color=PAL['latlon'], path_effects=HALO_S, zorder=17)

    # map text: smaller overall, and smaller still at smaller scales where the sheet is busier; 4 pt floor for the field
    TS = min(0.95, max(0.7, 0.9 - (scale - 10000) / 150000))
    for t in ax.texts:
        t.set_fontsize(max(4.0, t.get_fontsize() * TS)); t.set_clip_on(True)     # labels near the edge stay inside the frame

    # ------------------------------------------------------------------ front: margin info
    def emm(e): return MX0 + (e - E0) / scale * 1000
    def nmm(n): return MY0 + (n - N0) / scale * 1000
    for i, e in enumerate(GX):
        s = f'{e:06d}'; lbl = '$^{' + s[0] + '}$' + s[1:3]
        P.text(emm(e), MY0 - 1.2, lbl + ('$^{000\\mathrm{m}E}$' if i == 0 else ''), fontsize=6.5, ha='center', va='top', fontweight='bold')
        P.text(emm(e), MY0 + MH + 1.2, lbl, fontsize=6.5, ha='center', va='bottom', fontweight='bold')
    for n in GY:
        s = f'{n:07d}'; lbl = '$^{' + s[:2] + '}$' + s[2:4]
        P.text(MX0 - 1.2, nmm(n), lbl, fontsize=6.5, ha='right', va='center', fontweight='bold')
        P.text(MX0 + MW + 1.2, nmm(n), lbl, fontsize=6.5, ha='left', va='center', fontweight='bold')
    if scale <= 30000:     # 100 m ticks around the frame
        for e in range(int(math.ceil(E0 / 100)) * 100, int(E1) + 1, 100):
            if e % 1000 == 0: continue
            t = 1.0 if e % 500 else 1.6
            for y0, d in ((MY0, -t), (MY0 + MH, t)): P.plot([emm(e)] * 2, [y0, y0 + d], color='black', lw=0.4)
            if e % 500 == 0 and scale <= 15000:
                for y0, va in ((MY0 - 1.8, 'top'), (MY0 + MH + 1.8, 'bottom')): P.text(emm(e), y0, '5', fontsize=4.2, ha='center', va=va, color='#444')
        for n in range(int(math.ceil(N0 / 100)) * 100, int(N1) + 1, 100):
            if n % 1000 == 0: continue
            t = 1.0 if n % 500 else 1.6
            for x0, d in ((MX0, -t), (MX0 + MW, t)): P.plot([x0, x0 + d], [nmm(n)] * 2, color='black', lw=0.4)
            if n % 500 == 0 and scale <= 15000:
                P.text(MX0 - 2.2, nmm(n), '5', fontsize=4.2, ha='right', va='center', color='#444')
                P.text(MX0 + MW + 2.2, nmm(n), '5', fontsize=4.2, ha='left', va='center', color='#444')

    clat, clon = G.inv.transform((E0 + E1) / 2, (N0 + N1) / 2)[::-1]
    dec, dchg, year = declination(clat, clon, when=when)
    conv = G.convergence(clat, clon)
    gma = dec - conv
    gm = round(mils(abs(gma)))
    add_mag = gma >= 0
    if magnorth:        # magnetic-north lines every 30 mm of paper: lay the compass edge along one to set it
        g = math.radians(gma); sp = 30 * scale / 1000; R = math.hypot(E1 - E0, N1 - N0)
        cx, cy = (E0 + E1) / 2, (N0 + N1) / 2
        for k in range(-int(R // sp) - 1, int(R // sp) + 2):
            px, py = cx + k * sp * math.cos(g), cy - k * sp * math.sin(g)
            ax.plot([px - R * math.sin(g), px + R * math.sin(g)], [py - R * math.cos(g), py + R * math.cos(g)],
                    color=PAL['latlon'], lw=0.4, zorder=11.5)
    sc = f'{scale:,}'.replace(',', ' ')
    fmt = lambda v: f'{v / 1000:g} km' if v >= 1000 else f'{v:g} m'
    full = (title or 'Map').strip()
    short = short_name(full)

    yb = 8.6                                   # bottom info row: name, scale bar, key numbers
    nt = P.text(MX0, yb, short + (f'   ·   {sheet_no}' if n_sheets > 1 else ''), fontsize=10, fontweight='bold', va='center')
    x = MX0 + nt.get_window_extent(fig.canvas.get_renderer()).width / fig.dpi * 25.4 + 4
    if n_sheets > 1:        # where this sheet sits in the series; centred a bit high so it keeps the 6 mm edge
        x = _index(P, x, yb + 0.7, series, labels, sheet_no, MW / MH, PAL['hl']) + 4
    unit = scale / 100          # metres per 10 mm
    bx0, by0 = max(MX0 + 42, x), yb - 0.65
    for i in range(5): P.add_patch(Rectangle((bx0 + i * 2, by0), 2, 1.3, fc='black' if i % 2 == 0 else 'white', ec='black', lw=0.35))
    for i in range(5): P.add_patch(Rectangle((bx0 + 10 + i * 10, by0), 10, 1.3, fc='white' if i % 2 == 0 else 'black', ec='black', lw=0.35))
    for i, xx in enumerate([bx0] + [bx0 + 10 * k for k in range(1, 7)]):
        v = unit if i == 0 else unit * (i - 1)
        P.text(xx, by0 + 1.7, fmt(v) if i in (0, 6) else (f'{v:g}' if v < 1000 else f'{v / 1000:g}'), fontsize=4.6, ha='center', va='bottom')
    P.text(MX0 + MW, yb, (f"1 : {sc}  ·  1 mm = {fmt(scale / 1000)}  ·  contours {CI} m  ·  "
                          f"MAG → GRID {'+' if add_mag else '−'} {gm} mils\n"
                          f"Print at 100 %  ·  © OpenStreetMap contributors, Copernicus DEM  ·  legend on back"),
           fontsize=5.0, ha='right', va='center', linespacing=1.5)

    # ------------------------------------------------------------------ back: everything else
    bfig = plt.figure(figsize=(PW * MM, PH * MM))
    B = bfig.add_axes([0, 0, 1, 1]); B.set_axis_off(); B.set_xlim(0, PW); B.set_ylim(0, PH)
    X0 = 14
    gzd = mgrs(clat, clon, 0)
    B.text(X0, PH - 12, full.upper(), fontsize=15, fontweight='bold', va='top')
    B.text(X0, PH - 20, f'LAND NAVIGATION MAP   1 : {sc}' + (f'   ·   SHEET {sheet_no}  (set of {n_sheets})' if n_sheets > 1 else '')
           + (f'   ·   front label "{short}"' if short != full.upper() else ''), fontsize=8, va='top')
    B.text(X0, PH - 24.5, f'UTM {G.zone}N · WGS 84 · MGRS {gzd[:3]} {gzd[3:5]}  ·  contour interval {CI} m (index {5 * CI} m)  ·  '
           f'sheet centre {clat:.5f}° N {clon:.5f}° E  ·  OSM data {osm.timestamp}  ·  made {when:%Y-%m-%d}',
           fontsize=6.2, va='top', color='#333')

    LX, LY, STEP, PER_COL, CW = X0, PH - 36, 3.7, 17, 46
    B.text(LX, LY + 4, 'LEGEND', fontsize=7.5, fontweight='bold', va='center')
    st = {'c': 0, 'r': 0}

    def row(draw, text):
        x, y = LX + st['c'] * CW, LY - st['r'] * STEP
        draw(x, y); B.text(x + 9.5, y, text, fontsize=6.0, va='center')
        st['r'] += 1
        if st['r'] == PER_COL: st['c'] += 1; st['r'] = 0

    def Ln(c, w, ls='-', casing=None):
        def d(x, y):
            if casing: B.plot([x, x + 8], [y, y], color='black', lw=casing, solid_capstyle='butt')
            B.plot([x, x + 8], [y, y], color=c, lw=w, ls=ls, solid_capstyle='butt')
        return d

    def Ar(fc, hatch=None, ec='none'):
        def d(x, y): B.add_patch(Rectangle((x, y - 1.3), 8, 2.6, fc=fc, ec=ec, hatch=hatch, lw=0))
        return d

    def D(fn): return fn
    row(Ln(PAL['r1'], 2.2, casing=3.0), 'Main road')
    row(Ln(PAL['r2'], 1.85, casing=2.6), 'Secondary road')
    row(Ln(PAL['r3'], 1.45, casing=2.2), 'Tertiary road')
    row(Ln('white', 1.0, casing=1.7), 'Minor road')
    row(Ln('black', 0.55), 'Service road, access')
    row(Ln('black', 0.85, ls=(0, (4, 1.6))), 'Track (unpaved)')
    row(Ln('black', 0.6, ls=(0, (1.8, 1.4))), 'Footpath / trail')
    row(D(lambda x, y: (B.plot([x, x + 8], [y, y], color=PAL['route'], lw=2.6, alpha=0.55, solid_capstyle='butt'),
                        B.plot([x, x + 8], [y, y], color='black', lw=0.6, ls=(0, (1.8, 1.4))))), 'Marked hiking route')
    row(D(lambda x, y: B.text(x + 4, y, 'Trail name', fontsize=4.3, style='italic', color=PAL['trail'], ha='center', va='center')), 'Trail name (OSM)')

    def cable(x, y):
        B.plot([x, x + 8], [y, y], color='black', lw=0.9)
        for xx in (x + 2.5, x + 5.5): B.plot([xx, xx], [y - 0.9, y + 0.9], color='black', lw=0.9)
    row(cable, 'Cable car / lift')
    row(D(lambda x, y: (B.plot([x, x + 8], [y, y], color='#333', lw=0.45), B.plot([x + 1, x + 4, x + 7], [y] * 3, 'o', ms=1.3, color='#333'))), 'Power line, pylons')
    row(D(lambda x, y: (B.plot([x, x + 8], [y + 0.7, y + 0.7], color=C_WATER, lw=1.4), B.plot([x, x + 8], [y - 0.7, y - 0.7], color=C_WATER, lw=0.75))), 'River / stream')
    row(Ar(C_WOOD), 'Woods / forest')
    row(Ar(C_SCRUB, hatch='....', ec=PAL['scrub_ec']), 'Scrub, bushes')
    if fields:
        row(D(lambda x, y: B.add_patch(Rectangle((x, y - 1.3), 8, 2.6, fc=PAL['open'], ec=PAL['open_ec'], lw=0.25))), 'Open field, meadow')

    def bld(x, y):
        B.add_patch(Rectangle((x, y - 1.3), 8, 2.6, fc=C_BUILT, ec=PAL['built_ec'], hatch=PAL['built_hatch'], lw=0))
        for xx in (x + 1, x + 4.2): B.add_patch(Rectangle((xx, y - 0.8), 2, 1.6, fc='#3c3c3c', lw=0))
    row(bld, 'Built-up, buildings')
    row(D(lambda x, y: (B.plot([x, x + 8], [y + 0.7, y + 0.7], color=C_CONT, lw=0.68), B.plot([x, x + 8], [y - 0.7, y - 0.7], color=C_CONT, lw=0.27))), f'Contours {5 * CI} m / {CI} m')

    def cliff(x, y):
        B.plot([x, x + 8], [y + 0.6, y + 0.6], color='black', lw=0.8)
        for xx in np.arange(x + 0.5, x + 8, 1.1): B.plot([xx, xx], [y + 0.6, y - 0.6], color='black', lw=0.5)
    row(cliff, 'Cliff, rock face')
    if show_fence:
        def fence(x, y):
            B.plot([x, x + 8], [y + 0.7, y + 0.7], color='black', lw=0.4)
            for xx in (x + 1.5, x + 4, x + 6.5): B.plot([xx, xx], [y + 0.4, y + 1.0], color='black', lw=0.4)
            B.plot([x, x + 8], [y - 0.8, y - 0.8], color='#333', lw=1.0)
        row(fence, 'Fence / wall')
    row(D(lambda x, y: (B.plot(x + 2, y, '^', ms=4.2, color='black'), B.text(x + 4, y, '1066', fontsize=4.5, va='center', fontweight='bold'))), 'Summit, height')
    row(D(lambda x, y: (B.plot(x + 2, y, 'o', ms=1.4, color='black'), B.text(x + 3.2, y, '873', fontsize=4.5, va='center'))), 'Spot height (DEM)')

    def cross(x, y):
        B.plot([x + 2, x + 2], [y - 1.4, y + 1.4], color='black', lw=1.2); B.plot([x + 1.1, x + 2.9], [y + 0.5, y + 0.5], color='black', lw=1.2)
        B.plot([x + 6, x + 6], [y - 1.0, y + 1.0], color='black', lw=0.8); B.plot([x + 5.4, x + 6.6], [y + 0.4, y + 0.4], color='black', lw=0.8)
        B.plot(x + 6, y - 1.0, 'o', ms=1.4, color='black')
    row(cross, 'Large cross / church')

    def mast(x, y):
        B.plot([x + 1, x + 2, x + 3], [y - 1.3, y + 1.3, y - 1.3], color='black', lw=0.8)
        B.plot(x + 6, y, 'o', ms=2.8, mfc='white', mec='black', mew=0.7); B.plot(x + 6, y, 'o', ms=0.9, color='black')
    row(mast, 'Comms mast / tower')

    def hut(x, y):
        B.plot(x + 2, y, 's', ms=3.0, mfc='white', mec='black', mew=0.7); B.plot(x + 2, y + 0.9, '^', ms=2.2, color='black')
        B.plot(x + 6, y, marker=(3, 0, 0), ms=2.6, mfc='white', mec='black', mew=0.5, ls='none')
    row(hut, 'Mountain hut / shelter')
    row(D(lambda x, y: (B.plot(x + 2, y, 'o', ms=2.6, mfc='white', mec=C_WATER, mew=0.8), B.plot(x + 6, y, 'o', ms=2.2, mfc=C_WATER, mec='white', mew=0.3))), 'Spring / drinking water')

    def view(x, y):
        B.plot(x + 2, y, marker=(5, 1, 0), ms=4.0, mfc='white', mec='black', mew=0.5)
        B.plot(x + 6, y, 's', ms=3.0, mfc='none', mec='black', mew=0.6); B.plot(x + 6, y, 'x', ms=2.0, color='black', mew=0.5)
    row(view, 'Viewpoint / ruin')

    def info(x, y):
        B.plot(x + 2, y, 's', ms=2.6, mfc=PAL['info'], mec='black', mew=0.5); B.text(x + 2, y, 'i', fontsize=3.6, ha='center', va='center', fontweight='bold')
        B.plot(x + 6, y, marker='$\\pi$', ms=3.6, color=PAL['picnic'], ls='none')
    row(info, 'Info board / picnic site')

    def park(x, y):
        B.text(x + 2, y, 'P', fontsize=5.4, fontweight='bold', color='white', ha='center', va='center', bbox=dict(boxstyle='square,pad=0.15', fc=PAL['park'], ec='none'))
        B.plot(x + 6, y, marker='|', ms=3.5, mew=1.2, color='black', ls='none')
    row(park, 'Parking / gate')
    row(D(lambda x, y: (B.plot([x, x + 8], [y, y], color='black', lw=0.45), B.plot([x + 4, x + 4], [y - 1.3, y + 1.3], color='black', lw=0.45))), '1 km UTM grid line')
    if checkpoints:
        row(D(lambda x, y: (B.plot(x + 4, y, 'o', ms=9, mfc='none', mec=PAL['cp'], mew=0.8), B.plot(x + 4, y, 'o', ms=1, color=PAL['cp']))), 'Checkpoint (numbered)')
    if tracks:
        row(D(lambda x, y: B.plot([x, x + 8], [y, y], color=PAL['track'], lw=2.0, alpha=0.75 if mono else 0.6,
                                  ls=(0, (3, 1.5)) if mono else '-', solid_capstyle='butt')), 'Your GPS track')
    if trail_marks:
        row(D(lambda x, y: (_dot(B, x + 2, y, 'start', PAL, 4), _dot(B, x + 6, y, 'end', PAL, 4))),
            'Trail start / end (no. = profile)')
    if magnorth:
        row(D(lambda x, y: B.plot([x + 3, x + 5], [y - 1.3, y + 1.3], color=PAL['latlon'], lw=0.5)), 'Magnetic-north line')
    assert st['c'] * PER_COL + st['r'] <= 2 * PER_COL, 'legend would run into the north diagram'
    notes_y = LY - PER_COL * STEP - 2
    B.text(LX, notes_y, (('Edge ticks every 100 m.  ' if scale <= 30000 else '')
                         + f"{'Grey' if mono else 'Blue'} ticks: every {tick_min:g}' of latitude / longitude.  "
                         + f'1 cm = {fmt(scale / 100)}, 1 mm = {fmt(scale / 1000)}, 1 km grid square = {1e6 / scale:g} mm.'
                         + ('  Magnetic-north lines every 30 mm.' if magnorth else '')),
           fontsize=5.8, va='top', color='#333')

    # north diagram, right of the legend
    NX = LX + 2 * CW + 8
    B.text(NX, LY + 4, 'NORTH DIAGRAM', fontsize=7.5, fontweight='bold', va='center')
    bx, by, Lh = NX + 6, LY - 30, 22

    def ray(ang, length, **kw):
        a = math.radians(ang); x1, y1 = bx + length * math.sin(a), by + length * math.cos(a)
        B.plot([bx, x1], [by, y1], color='black', **kw); return x1, y1
    sgn = lambda v: 1 if v >= 0 else -1
    xt, yt = ray(-7 * sgn(conv), Lh, lw=0.8); B.plot(xt, yt + 0.9, marker='*', ms=5, color='black')
    B.text(xt - 1.2 * sgn(conv), yt + 0.8, 'TN', fontsize=5.5, ha='right' if conv >= 0 else 'left', va='center')
    xg, yg = ray(0, Lh, lw=0.8); B.add_patch(Rectangle((xg - 0.8, yg), 1.6, 1.6, fc='black', lw=0))
    B.text(xg + 1.4, yg + 1.7, 'GN', fontsize=5.5, fontweight='bold', va='center')
    am = 22 * sgn(gma)
    xm, ym = ray(am, Lh, lw=0.8); a = math.radians(am)
    B.add_patch(MPoly([[xm, ym], [xm - 2.8 * math.sin(a) - 0.9 * math.cos(a), ym - 2.8 * math.cos(a) + 0.9 * math.sin(a)],
                       [xm - 2.8 * math.sin(a), ym - 2.8 * math.cos(a)]], closed=True, fc='black', lw=0))
    B.text(xm + 0.8, ym, 'MN', fontsize=5.5, va='bottom')
    B.text(bx + 3.5, by + 4.5, f"GMA {deg_min(abs(gma))}\n{mils(abs(gma)):.0f} mils", fontsize=5.2, va='center')
    ew = 'E' if dec >= 0 else 'W'
    B.text(NX + 22, LY, (f"Declination {deg_min(abs(dec))} {ew} ({mils(abs(dec)):.0f} mils)\n"
                         f"WMM2025, {when:%b %Y}, {'+' if dchg >= 0 else '−'}{abs(dchg) * 60:.0f}' /yr\n"
                         f"Grid convergence {deg_min(abs(conv))}\n\n"
                         f"MAG → GRID: {'+' if add_mag else '−'} {gm} mils\nGRID → MAG: {'−' if add_mag else '+'} {gm} mils\n"
                         f"(angles exaggerated; NATO mils, 6400 = 360°)"),
           fontsize=5.8, va='top', linespacing=1.35)

    # grid reference how-to, worked on a real point of this sheet: the highest named summit, else the centre
    cand = [p for p in points if p[0] == 'peak' and inframe(p[1], p[2]) and p[3]]
    def ele(p):
        try: return float(p[4])
        except Exception: return -1
    if cand:
        ex = max(cand, key=ele); exn, exe, exnm = ex[3] + (f' ▲{ex[4]}' if ex[4] else ''), ex[1], ex[2]
    else:
        exn, exe, exnm = 'Sheet centre', (E0 + E1) / 2, (N0 + N1) / 2
    lo_x, la_x = G.inv.transform(exe, exnm)
    mg = mgrs(la_x, lo_x, 5); gz, sq, e5, n5 = mg[:3], mg[3:5], mg[5:10], mg[10:15]
    GY0 = notes_y - 10
    B.text(LX, GY0 + 4, 'GRID REFERENCE', fontsize=7.5, fontweight='bold', va='center')
    B.text(LX, GY0, (f"Read RIGHT, then UP.  Ruler: 1 mm = {fmt(scale / 1000)}.\n"
                     f"Example: {exn}\n"
                     f"  1. Vertical grid line left of it: {e5[:2]}.  Measure right: {int(e5[2:4]) * 10} m "
                     f"= {int(e5[2:4]) * 10 / (scale / 1000):g} mm  →  {e5[:4]}\n"
                     f"  2. Horizontal line below it: {n5[:2]}.  Measure up: {int(n5[2:4]) * 10} m "
                     f"= {int(n5[2:4]) * 10 / (scale / 1000):g} mm  →  {n5[:4]}\n"
                     f"  8-figure (10 m): {sq} {e5[:4]} {n5[:4]}     full MGRS (1 m): {gz} {sq} {e5} {n5}"),
           fontsize=5.8, va='top', linespacing=1.45)

    PY0 = GY0 - 30
    land = PW > PH
    B.text(LX, PY0 + 4, 'PRINTING', fontsize=7.5, fontweight='bold', va='center')
    B.text(LX, PY0, (f"Paper: {paper} {'landscape' if land else 'portrait'}, double-sided, flip on {'short' if land else 'long'} edge.\n"
                     f"Scale: 100 % / actual size, no 'fit to page'.  Check: 1 km grid square = {1e6 / scale:g} mm on the front.\n"
                     f"This PDF: {n_sheets} sheet{'s' if n_sheets > 1 else ''}, {total_pages} pages"
                     + (f"; last page = route card (one side)" if has_card else '') + ".  "
                     f"This sheet: page {page_no} (front), {page_no + 1} (back)"
                     + (f", {page_no + 2}–{page_no + 1 + trail_pages} trail profiles" if trail_pages else '') + ".\n"
                     f"Test-print one sheet first."),
           fontsize=5.8, va='top', linespacing=1.45)
    if ov:      # landscape: right column under the north diagram; portrait: full width under the printing notes
        x, y0, x1, y1 = (NX, 30, PW - 14, LY - 40) if land else (X0, 30, PW - 14, PY0 - 26)
        B.text(x, y1 + 4, f'SHEET LAYOUT  ·  this is sheet {sheet_no}', fontsize=7.5, fontweight='bold', va='center')
        _draw_overview(bfig, [x / PW, y0 / PH, (x1 - x) / PW, (y1 - y0) / PH], ov, frames, labels, sheet_no, PAL)

    B.text(X0, 12, (f"© OpenStreetMap contributors (ODbL), data {osm.timestamp}.  Relief: Copernicus DEM GLO-30 © DLR e.V. 2010-2014, "
                    f"© Airbus DS 2014-2018, provided under COPERNICUS by the EU and ESA.\n"
                    f"Not an official map; verify on the ground."),
           fontsize=5.2, va='bottom', linespacing=1.5, color='#333')

    return fig, bfig, dict(declination=dec, gma=gma, grid_mag_mils=gm, spots=len(spots), features=len(feats),
                           osm_date=osm.timestamp)
