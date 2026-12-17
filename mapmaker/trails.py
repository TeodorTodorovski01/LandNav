"""Trail pages: height profiles of the trails on each sheet (your GPS tracks, OSM marked hiking routes, named
paths), coloured by gradient, with walking times (DIN 33466), SAC difficulty and where each trail enters / leaves
the sheet."""
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.patches import Rectangle
from shapely.geometry import LineString, MultiLineString, box
from shapely.ops import linemerge

from .geo import latin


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

KINDS = ('your track', 'marked route', 'path', 'unnamed path')  # order on the trail pages
TRAILS_PER_PAGE = {False: 4, True: 3}           # portrait, landscape
MIN_ON_SHEET = {'your track': 1, 'marked route': 200, 'path': 1000, 'unnamed path': 1000}   # m on the sheet to get a profile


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


def _trail_data(G, frames, osm, dem, tracks, unnamed=False):
    """Every trail in the series area, resampled every STEP_M m: height (smoothed over ~100 m), gradient, SAC grade,
    faint-trail / steps flags and the sheets each sample lies on. Trails: your GPS tracks (whole), OSM marked hiking
    routes and named paths (clipped to the area, 500 m margin). unnamed=True: also unnamed paths / tracks, one trail per
    stretch between junctions that is >= 1 km in the area (for places like Kitka where OSM names nothing)."""
    import shapely
    from scipy.ndimage import uniform_filter1d
    E0, E1 = min(f[0] for f in frames) - 500, max(f[1] for f in frames) + 500
    N0, N1 = min(f[2] for f in frames) - 500, max(f[3] for f in frames) + 500

    def fwd(c):
        a = np.asarray(c, float); x, y = G.fwd.transform(a[:, 0], a[:, 1]); return np.column_stack([x, y])
    groups = {}             # (kind, key) -> (name, [xy arrays], clip to area?)
    tagged, tags = [], []   # OSM ways carrying difficulty info: (sac grade, faint, steps)
    loose = []              # unnamed paths / tracks (only with unnamed=True)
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
        hw = p.get('highway')
        free = unnamed and not keys and not p.get('name') and (hw in ('path', 'track', 'bridleway') or
                                                              (hw == 'footway' and p.get('footway') not in ('sidewalk', 'crossing')))
        if keys or any(tech) or free:
            xy = fwd(g['coordinates'])
            if free: loose.append(LineString(xy))
            for key in keys:
                groups.setdefault(key, (key[1], [], True))[1].append(xy)
            if any(tech):
                tagged.append(LineString(xy)); tags.append(tech)
    tree, tags = (shapely.STRtree(tagged), np.array(tags, int)) if tagged else (None, None)
    area = box(E0, N0, E1, N1)
    if loose:
        geom = linemerge(MultiLineString(loose)).intersection(area)
        runs = sorted((gm for gm in getattr(geom, 'geoms', [geom]) if gm.geom_type == 'LineString' and gm.length >= 1000),
                      key=lambda gm: -gm.length)
        for k, gm in enumerate(runs[:30], 1):
            groups[('unnamed path', k)] = (f'Path {k}', [np.asarray(gm.coords)], False)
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


def _time_strip(A, x0, x1, y, D, H, dmax):
    """Walking time along the profile (DIN 33466, left to right), under the km axis: alternating 15-min blocks,
    taller ticks at 30 min and 1 h. Climbs make the blocks shorter, so they are uneven on purpose."""
    m = ~np.isnan(D)                                              # NaN = break between track segments
    D, H = D[m], H[m]
    dh = np.nan_to_num(np.diff(H))
    up, dn = np.r_[0, np.cumsum(np.clip(dh, 0, None))], np.r_[0, np.cumsum(np.clip(-dh, 0, None))]
    h, v = D / 4, up / 300 + dn / 500
    T = np.maximum(h, v) + np.minimum(h, v) / 2                   # hours from the start, never decreasing
    X = lambda d: x0 + d / dmax * (x1 - x0)
    q = np.arange(0, T[-1] + 1e-9, 0.25)
    xs = [X(np.interp(t, T, D)) for t in q] + [X(D[-1])]
    for k in range(len(xs) - 1):
        A.add_patch(Rectangle((xs[k], y), xs[k + 1] - xs[k], 1.0, fc='white' if k % 2 else '#333', ec='#333', lw=0.3))
    last = -1e9
    for t, x in zip(q, xs):
        if t and t % 0.5 == 0:
            A.plot([x, x], [y - (1.6 if t % 1 == 0 else 0.9), y + 1.0], color='black', lw=0.6 if t % 1 == 0 else 0.4)
            if x - last >= 5 and x1 - x >= 3:
                A.text(x, y - 1.8, f'{t:.0f} h' if t % 1 == 0 else f'{int(t)}:30', fontsize=4.8, ha='center', va='top')
                last = x
    A.text(x0 - 1.5, y + 0.5, 'time', fontsize=5.0, ha='right', va='center')


def _marks(trails, idx):
    """Profile number, where each trail enters and leaves sheet idx (its first and last sample on the sheet,
    overlap strips included): [(no, (E, N) start, (E, N) end), ...]."""
    out = []
    for no, t in enumerate(trails, 1):
        on = np.flatnonzero(t['inside'][idx])
        out.append((no, (t['E'][on[0]], t['N'][on[0]]), (t['E'][on[-1]], t['N'][on[-1]])))
    return out


def _dot(ax, x, y, key, PAL, ms, no=None, dx=0, dy=0, fs=5.5, **kw):
    """Trail start / end dot, labelled P<profile number>: not checkpoint <n>, and not T as in SAC T1-T6."""
    ax.plot(x, y, 'o', ms=ms, color=PAL[key], mec=PAL['dot_edge'] if key == 'start' else ('white' if PAL['end'] != 'white' else 'black'),
            mew=0.7, **kw)
    if no is not None:
        ax.text(x + dx, y + dy, f'P{no}', fontsize=fs, fontweight='bold', color='black' if PAL['end'] == 'white' else PAL[key],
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
    A.text(X0 + 157.5, y, 'start / end on this sheet, P1, P2… on the map' if PW > PH else 'start / end on sheet',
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
                  'smoothed over ~100 m, so short steep steps don\'t show.\nTime strip under each profile: 15-min blocks walking left to right '
                  '(long tick 1 h, short 30 min); shorter blocks = climbing.', fontsize=5.6, va='center', color='#333')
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
        A.text(X0, y, (f"P{no}.  {t['name'][:40]}  ({t['kind']})  ·  {t['km']:.1f} km  ↑ {up_a:.0f} m  ↓ {dn_a:.0f} m  ·  "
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
        _time_strip(A, X0 + 8, PW - X0, top - ph - 8.5, D, H, dmax)
        y = top - ph - gap
    return fig
