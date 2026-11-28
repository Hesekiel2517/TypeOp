# -*- coding: utf-8 -*-
"""morphing.py — glyph-to-glyph morphing, pure Python. Two methods:

CONTOUR (shape-stable, fast): source and target rings are paired by
area, resampled to a common point count, start-aligned and blended
linearly. Mismatch-tolerant: extra source rings shrink into their
centroid, extra target rings grow out of it.

SDF (topology changes): both glyphs are rasterized to signed distance
fields, blended per cell, and the iso contour of the blend is
extracted with oriented marching squares — holes emerge and merge
organically (I to O just works).
"""

import math

from earcut.earcut import earcut

from .outlines import glyph_groups, classify


# ---------------------------------------------------------------------------
# Shared
# ---------------------------------------------------------------------------

def _rings_of(face, glyph):
    """All rings of a glyph (outer + holes, classified and oriented).
    """
    rings = []
    for group in glyph_groups(face, glyph):
        rings.append(group['outer'])
        rings.extend(group['holes'])
    return rings


def _normalize_target(rings, face_a, glyph_a, face_b, glyph_b):
    """Target rings into the source space: match cap heights and align
    advance centers (the baseline is y=0 in both spaces).
    """
    s = face_a.cap_height / float(face_b.cap_height)
    ca = face_a.advance(glyph_a) / 2.0
    cb = face_b.advance(glyph_b) * s / 2.0
    dx = ca - cb
    return [[(x * s + dx, y * s) for (x, y) in ring] for ring in rings]


def _ring_area(ring):
    a = 0.0
    n = len(ring)
    for i in range(n):
        x0, y0 = ring[i]
        x1, y1 = ring[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return a / 2.0


def _centroid(ring):
    n = len(ring)
    return (sum(p[0] for p in ring) / n, sum(p[1] for p in ring) / n)


def _tessellate_rings(rings):
    """Rings -> (verts, tri_faces, loops) via classify + earcut.
    """
    verts = []
    faces = []
    loops = []
    for region in classify(rings):
        base = len(verts)
        flat = []
        holes = []
        for ri, ring in enumerate([region['outer']] + region['holes']):
            if ri > 0:
                holes.append(len(verts) - base)
            idxs = []
            for p in ring:
                idxs.append(len(verts))
                verts.append(p)
                flat.append(p[0])
                flat.append(p[1])
            loops.append(idxs)
        tris = earcut(flat, holes or None, 2)
        for k in range(0, len(tris), 3):
            faces.append((base + tris[k], base + tris[k + 1],
                          base + tris[k + 2]))
    return verts, faces, loops


# ---------------------------------------------------------------------------
# Method 1: contour morphing
# ---------------------------------------------------------------------------

def _resample_n(ring, n):
    """Resamples a ring to exactly n points by arc length.
    """
    lens = []
    total = 0.0
    m = len(ring)
    for i in range(m):
        x0, y0 = ring[i]
        x1, y1 = ring[(i + 1) % m]
        d = math.hypot(x1 - x0, y1 - y0)
        lens.append(d)
        total += d
    if total <= 1e-12:
        return [ring[0]] * n
    out = []
    step = total / n
    target = 0.0
    acc = 0.0
    seg = 0
    for _k in range(n):
        while seg < m and acc + lens[seg] < target - 1e-12:
            acc += lens[seg]
            seg += 1
        if seg >= m:
            out.append(ring[0])
            continue
        t = (target - acc) / max(lens[seg], 1e-12)
        x0, y0 = ring[seg]
        x1, y1 = ring[(seg + 1) % m]
        out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
        target += step
    return out


def _align_start(a, b):
    """Start index of b with optimal rotation relative to a (both same length)."""
    n = len(a)
    best_off, best_cost = 0, None
    for off in range(n):
        cost = 0.0
        for i in range(0, n, max(n // 24, 1)):     # a sample is enough
            ax, ay = a[i]
            bx, by = b[(i + off) % n]
            cost += (ax - bx) ** 2 + (ay - by) ** 2
        if best_cost is None or cost < best_cost:
            best_cost, best_off = cost, off
    return b[best_off:] + b[:best_off]


def contour_morph_rings(rings_a, rings_b, amount):
    """Blends paired, resampled, start-aligned rings linearly.
    Mismatch-tolerant: extra SOURCE rings shrink into their centroid,
    extra TARGET rings grow out of it.
    """
    order_a = sorted(range(len(rings_a)),
                     key=lambda i: -abs(_ring_area(rings_a[i])))
    order_b = sorted(range(len(rings_b)),
                     key=lambda i: -abs(_ring_area(rings_b[i])))
    out = []
    for k in range(max(len(order_a), len(order_b))):
        ra = rings_a[order_a[k]] if k < len(order_a) else None
        rb = rings_b[order_b[k]] if k < len(order_b) else None
        if ra is not None and rb is None:
            cx, cy = _centroid(ra)
            s = 1.0 - amount
            if s <= 1e-4:
                continue
            out.append([(cx + (x - cx) * s, cy + (y - cy) * s)
                        for (x, y) in ra])
            continue
        if ra is None and rb is not None:
            cx, cy = _centroid(rb)
            s = amount
            if s <= 1e-4:
                continue
            out.append([(cx + (x - cx) * s, cy + (y - cy) * s)
                        for (x, y) in rb])
            continue
        n = max(len(ra), len(rb), 32)
        ra = _resample_n(ra, n)
        rb = _align_start(ra, _resample_n(rb, n))
        out.append([(ax + (bx - ax) * amount, ay + (by - ay) * amount)
                    for (ax, ay), (bx, by) in zip(ra, rb)])
    return out


# ---------------------------------------------------------------------------
# Method 2: SDF morphing (scanline raster + chamfer + marching squares)
# ---------------------------------------------------------------------------

class _Grid(object):
    __slots__ = ('res', 'x0', 'y0', 'cell', 'vals')

    def __init__(self, res, x0, y0, cell):
        self.res = res
        self.x0 = x0
        self.y0 = y0
        self.cell = cell
        self.vals = [0.0] * (res * res)


def _rasterize_sdf(rings, res, x0, y0, cell):
    """Rings -> signed distance field (negative inside) on res x res.
    Chamfer 3/4 in two passes, result in cell units.
    """
    from .gridcaps import _Scanline
    scan = _Scanline(rings) if rings else None
    inf = 1e9
    inside = [False] * (res * res)
    if scan is not None:
        for j in range(res):
            y = y0 + (j + 0.5) * cell
            row = j * res
            for i in range(res):
                inside[row + i] = scan.inside(x0 + (i + 0.5) * cell, y)

    def chamfer(mask):
        d = [0.0 if mask[k] else inf for k in range(res * res)]
        for j in range(res):
            row = j * res
            for i in range(res):
                k = row + i
                if d[k] == 0.0:
                    continue
                best = d[k]
                if i > 0:
                    best = min(best, d[k - 1] + 3)
                if j > 0:
                    best = min(best, d[k - res] + 3)
                    if i > 0:
                        best = min(best, d[k - res - 1] + 4)
                    if i < res - 1:
                        best = min(best, d[k - res + 1] + 4)
                d[k] = best
        for j in range(res - 1, -1, -1):
            row = j * res
            for i in range(res - 1, -1, -1):
                k = row + i
                if d[k] == 0.0:
                    continue
                best = d[k]
                if i < res - 1:
                    best = min(best, d[k + 1] + 3)
                if j < res - 1:
                    best = min(best, d[k + res] + 3)
                    if i < res - 1:
                        best = min(best, d[k + res + 1] + 4)
                    if i > 0:
                        best = min(best, d[k + res - 1] + 4)
                d[k] = best
        return d

    d_out = chamfer(inside)                     # distance to the inside
    d_in = chamfer([not b for b in inside])     # distance to the outside
    g = _Grid(res, x0, y0, cell)
    third = 1.0 / 3.0
    for k in range(res * res):
        g.vals[k] = (d_out[k] - d_in[k]) * third
    return g


# edges: 0=bottom(v0v1) 1=right(v1v2) 2=top(v3v2) 3=left(v0v3);
# bits: v0=1 v1=2 v2=4 v3=8 (inside = value below level).
# ORIENTED: segments run with the inside on the LEFT — only then
# do they chain head-to-tail into closed loops.
_MS_EDGES = {
    1: [(0, 3)], 2: [(1, 0)], 3: [(1, 3)], 4: [(2, 1)],
    6: [(2, 0)], 7: [(2, 3)], 8: [(3, 2)], 9: [(0, 2)],
    11: [(1, 2)], 12: [(3, 1)], 13: [(0, 1)], 14: [(3, 0)],
}


def _marching_squares(grid, level=0.0):
    """Iso-0 contours as ordered loops (with saddle resolver)."""
    res, cell = grid.res, grid.cell
    x0, y0 = grid.x0, grid.y0
    vals = grid.vals
    segments = []

    def interp(pa, pb, va, vb):
        t = (va - level) / (va - vb) if abs(va - vb) > 1e-12 else 0.5
        return (pa[0] + (pb[0] - pa[0]) * t, pa[1] + (pb[1] - pa[1]) * t)

    for j in range(res - 1):
        for i in range(res - 1):
            v = [vals[j * res + i], vals[j * res + i + 1],
                 vals[(j + 1) * res + i + 1], vals[(j + 1) * res + i]]
            case = sum(1 << k for k in range(4) if v[k] < level)
            if case in (0, 15):
                continue
            corners = [(x0 + (i + 0.5) * cell, y0 + (j + 0.5) * cell),
                       (x0 + (i + 1.5) * cell, y0 + (j + 0.5) * cell),
                       (x0 + (i + 1.5) * cell, y0 + (j + 1.5) * cell),
                       (x0 + (i + 0.5) * cell, y0 + (j + 1.5) * cell)]
            edge_pts = {
                0: interp(corners[0], corners[1], v[0], v[1]),
                1: interp(corners[1], corners[2], v[1], v[2]),
                2: interp(corners[3], corners[2], v[3], v[2]),
                3: interp(corners[0], corners[3], v[0], v[3]),
            }
            if case in (5, 10):                      # saddle: ask the centre
                center = sum(v) / 4.0 - level
                if case == 5:                        # v0+v2 inside
                    pairs = [(0, 1), (2, 3)] if center < 0 \
                        else [(0, 3), (2, 1)]
                else:                                # v1+v3 inside
                    pairs = [(3, 0), (1, 2)] if center < 0 \
                        else [(1, 0), (3, 2)]
            else:
                pairs = _MS_EDGES[case]
            for (ea, eb) in pairs:
                segments.append((edge_pts[ea], edge_pts[eb]))

    # chain segments into loops (end point hash)
    def key(p):
        return (round(p[0], 4), round(p[1], 4))

    start_map = {}
    for idx, (a, b) in enumerate(segments):
        start_map.setdefault(key(a), []).append((idx, a, b))
    loops = []
    used = set()
    for idx, (a, b) in enumerate(segments):
        if idx in used:
            continue
        loop = [a]
        cur = (a, b)
        cur_idx = idx
        while True:
            used.add(cur_idx)
            loop.append(cur[1])
            found = None
            for (cidx, ca, cb) in start_map.get(key(cur[1]), ()):
                if cidx not in used:
                    found = ((ca, cb), cidx)
                    break
            if found is None:
                break
            cur, cur_idx = found
            if key(cur[0]) == key(loop[0]) and len(loop) > 2:
                break
        if len(loop) > 3 and key(loop[0]) == key(loop[-1]):
            loops.append(loop[:-1])
    return [lp for lp in loops if abs(_ring_area(lp)) > (cell * cell)]


_SDF_CACHE = {}


def _glyph_sdf(face, glyph, rings, res, x0, y0, cell):
    key = (face.path if face is not None else '', glyph or '',
           res, round(x0, 2), round(y0, 2), round(cell, 4))
    g = _SDF_CACHE.get(key)
    if g is None:
        g = _SDF_CACHE[key] = _rasterize_sdf(rings, res, x0, y0, cell)
    return g


def sdf_morph_rings(rings_a, rings_b, amount, face_a, glyph_a, face_b,
                    glyph_b, res=72):
    """SDF blend → in-between contour loops. rings_b already normalised."""
    pts = [p for r in (rings_a + rings_b) for p in r] or [(0, 0)]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 1.0)
    win = span * 1.2 + 2.0                 # 10% margin per side, GUARANTEED
    cell = win / (res - 2)                 # res cell centres cover win
    x0 = (min(xs) + max(xs)) / 2.0 - win / 2.0
    y0 = (min(ys) + max(ys)) / 2.0 - win / 2.0
    ga = _glyph_sdf(face_a, glyph_a, rings_a, res, x0, y0, cell) \
        if rings_a else None
    gb = _glyph_sdf(face_b, glyph_b, rings_b, res, x0, y0, cell) \
        if rings_b else None
    blend = _Grid(res, x0, y0, cell)
    a = float(amount)
    va = ga.vals if ga is not None else None
    vb = gb.vals if gb is not None else None
    for k in range(res * res):
        sa = va[k] if va is not None else float(res)
        sb = vb[k] if vb is not None else float(res)
        blend.vals[k] = sa + (sb - sa) * a
    return _marching_squares(blend)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_MORPH_CACHE = {}


def tessellate_morph(face_a, glyph_a, face_b, glyph_b, amount,
                     method=0, res=72, quant=64, target_rel=1.0):
    """(verts, faces, loops) in the SOURCE font space for the morph
    in-between state.

    method: 0 = auto (contour when compatible, else SDF), 1 =
    contour, 2 = SDF. glyph_b = None morphs into nothing. amount is
    quantized to 1/quant (cache granularity). target_rel scales the
    target state about the pen origin (size factor).
    """
    amount = max(0.0, min(1.0, round(float(amount) * quant) / quant))
    key = (face_a.path, glyph_a,
           face_b.path if face_b else '', glyph_b or '',
           amount, method, res, round(target_rel, 4))
    cached = _MORPH_CACHE.get(key)
    if cached is not None:
        return cached

    rings_a = _rings_of(face_a, glyph_a)
    if glyph_b and face_b is not None:
        rings_b = _normalize_target(_rings_of(face_b, glyph_b),
                                    face_a, glyph_a, face_b, glyph_b)
        if abs(target_rel - 1.0) > 1e-9:
            # target size factor: the target state scales about the pen
            # origin, like a font-size change at that character.
            rings_b = [[(x * target_rel, y * target_rel) for (x, y) in r]
                       for r in rings_b]
    else:
        rings_b = []

    compatible = bool(rings_b) and len(rings_a) == len(rings_b)
    if method == 1 or (method == 0 and compatible):
        rings = contour_morph_rings(rings_a, rings_b, amount)
    elif method == 0 and not rings_b:
        # into nothing without forcing SDF: collapse to the centroid
        cx, cy = _centroid(rings_a[0]) if rings_a else (0.0, 0.0)
        s = 1.0 - amount
        rings = [[(cx + (x - cx) * s, cy + (y - cy) * s)
                  for (x, y) in r] for r in rings_a] if s > 1e-4 else []
    else:
        rings = sdf_morph_rings(rings_a, rings_b, amount,
                                face_a, glyph_a, face_b, glyph_b, res=res)

    result = _tessellate_rings([r for r in rings if len(r) >= 3])
    _MORPH_CACHE[key] = result
    return result
