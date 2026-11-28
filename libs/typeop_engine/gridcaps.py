# -*- coding: utf-8 -*-
"""gridcaps.py — quad-dominant caps: a regular quad grid inside the
glyph, a triangulated transition band to the contour, optional
contour-parallel rim loops (SDF isocontours) and a midpoint-split
pass that turns everything into quads.
"""

import math
from earcut.earcut import earcut

from .outlines import classify, _point_in_polygon


def _resample(contour, h):
    """Subdivides segments longer than h (contour shape unchanged).
    """
    out = []
    n = len(contour)
    for i in range(n):
        x0, y0 = contour[i]
        x1, y1 = contour[(i + 1) % n]
        out.append((x0, y0))
        length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        steps = int(length / h)
        for k in range(1, steps + 1):
            t = k / float(steps + 1)
            out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    return out


def _seg_dist_sq(px, py, x0, y0, x1, y1):
    dx, dy = x1 - x0, y1 - y0
    ll = dx * dx + dy * dy
    if ll <= 1e-18:
        ex, ey = px - x0, py - y0
        return ex * ex + ey * ey
    t = ((px - x0) * dx + (py - y0) * dy) / ll
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    ex, ey = px - (x0 + dx * t), py - (y0 + dy * t)
    return ex * ex + ey * ey


class _Segments(object):
    """All contour segments of a group with a bbox prefilter for distance tests."""

    def __init__(self, rings):
        self.segs = []
        for ring in rings:
            n = len(ring)
            for i in range(n):
                x0, y0 = ring[i]
                x1, y1 = ring[(i + 1) % n]
                self.segs.append((min(x0, x1), min(y0, y1),
                                  max(x0, x1), max(y0, y1),
                                  x0, y0, x1, y1))

    def clear_of(self, px, py, clearance):
        c2 = clearance * clearance
        for (bx0, by0, bx1, by1, x0, y0, x1, y1) in self.segs:
            if px < bx0 - clearance or px > bx1 + clearance \
                    or py < by0 - clearance or py > by1 + clearance:
                continue
            if _seg_dist_sq(px, py, x0, y0, x1, y1) < c2:
                return False
        return True


class _Scanline(object):
    """Even/odd interior test via per-row intersection lists: the x
    crossings with all rings are computed once per row; every point
    test afterwards is a binary search.
    """

    def __init__(self, rings):
        self._rings = rings
        self._rows = {}

    def _crossings(self, y):
        xs = self._rows.get(y)
        if xs is None:
            xs = []
            for ring in self._rings:
                n = len(ring)
                for i in range(n):
                    x0, y0 = ring[i]
                    x1, y1 = ring[(i + 1) % n]
                    if (y0 > y) != (y1 > y):
                        t = (y - y0) / (y1 - y0)
                        xs.append(x0 + t * (x1 - x0))
            xs.sort()
            self._rows[y] = xs
        return xs

    def inside(self, x, y):
        from bisect import bisect_right
        return bisect_right(self._crossings(y), x) % 2 == 1


def _remove_pinches(cells):
    """Resolves diagonal point touches: when two cell components meet
    only at a corner node, their boundary loops share that node —
    point-touching holes are invalid earcut input and create fans
    across the band. One of the two diagonal cells is dropped
    (deterministically the one with fewer neighbors); iterates until
    no pinch remains.
    """
    def neighbors(c):
        i, j = c
        return sum(1 for d in ((1, 0), (-1, 0), (0, 1), (0, -1))
                   if (i + d[0], j + d[1]) in cells)

    while True:
        pinch_cells = set()
        for (i, j) in cells:
            # ALL four diagonal directions from every present cell —
            # anchoring only on one corner missed pinches whose anchor
            # cell happened to be absent (field bug: Caladea-Bold 'O'
            # et al. fell back to triangle fans).
            for (di, dj) in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                b = (i + di, j + dj)
                if b not in cells:
                    continue
                if (i + di, j) not in cells and (i, j + dj) not in cells:
                    drop = min(((i, j), b),
                               key=lambda c: (neighbors(c), c))
                    pinch_cells.add(drop)
        if not pinch_cells:
            return cells
        cells -= pinch_cells


def _validate_loops(loops):
    """Simple + pairwise disjoint — otherwise the earcut input is invalid."""
    seen = set()
    for loop in loops:
        s = set(loop)
        if len(s) != len(loop):
            raise ValueError('boundary loop touches itself')
        if s & seen:
            raise ValueError('boundary loops share nodes')
        seen |= s


def _boundary_loops(cells):
    """Chain the boundary edges of the cell set (as (i,j) node pairs) into loops.
    Cells traversed CCW -> region border CCW, region holes CW (irrelevant
    for classify, it orients by itself)."""
    edges = {}
    for (i, j) in cells:
        for a, b in (((i, j), (i + 1, j)), ((i + 1, j), (i + 1, j + 1)),
                     ((i + 1, j + 1), (i, j + 1)), ((i, j + 1), (i, j))):
            if (b, a) in edges:
                del edges[(b, a)]          # interior edge: appears twice
            else:
                edges[(a, b)] = True

    start_map = {}
    for (a, b) in edges:
        start_map.setdefault(a, []).append(b)

    import math

    def _leftmost(cur, nxt, candidates):
        """At nodes with multiple boundary edges: take the sharpest left
        turn (the region lies to the left, the CCW traversal stays
        consistent — prevents figure-eight loops at diagonally
        touching cells).
        """
        d1 = (nxt[0] - cur[0], nxt[1] - cur[1])
        best, best_score = None, None
        for t in candidates:
            d2 = (t[0] - nxt[0], t[1] - nxt[1])
            score = math.atan2(d1[0] * d2[1] - d1[1] * d2[0],
                               d1[0] * d2[0] + d1[1] * d2[1])
            if best_score is None or score > best_score:
                best, best_score = t, score
        return best

    loops = []
    visited = set()
    for start_edge in list(edges):
        if start_edge in visited:
            continue
        a, b = start_edge
        loop = [a]
        cur, nxt = a, b
        ok = True
        while True:
            visited.add((cur, nxt))
            if nxt == loop[0]:
                break
            loop.append(nxt)
            outs = [t for t in start_map.get(nxt, ())
                    if (nxt, t) not in visited]
            if not outs:
                ok = False
                break
            cur, nxt = nxt, (outs[0] if len(outs) == 1
                             else _leftmost(cur, nxt, outs))
        if ok and len(loop) >= 4:
            loops.append(loop)
    return loops


def grid_tessellate(groups, cap_height, density=6.0, rim_loops=0,
                    smoothing=8):
    """Contour groups (font units) -> (verts, faces, loops),
    quad-dominant.

    density: cells per cap height. Glyphs are strokes — for stems to
    receive quad rows the cell size must be below the stroke width.
    Practical values: 16 (coarse) to 32 (fine). faces contains quads
    (grid) and triangles (transition band). loops = resampled contour
    loops (index lists, for walls and creases).
    """
    h = cap_height / max(density, 1.0)
    verts = []
    faces = []
    loops = []

    for group in groups:
        best = None
        h_used = h
        # Glyphs are strokes: at the requested density a thin or diagonal
        # stroke may hold no cell at all. The whole group then degraded
        # into a single earcut band (the fan artifacts on 'y', 'w', 'x'
        # and italics). Refine the cell size per group until the stroke
        # actually carries quads — coarse elsewhere, fine where needed.
        # cascade, best first:
        #  1) stitched quad band (all-quad, needs grid topology == glyph)
        #  2) grid + earcut band (quads inside, triangles in the band)
        #  3) plain earcut (hairlines)
        # Each stage may refine the cell size once — a thin or diagonal
        # stroke holds no cell at the requested density.
        # 1) try to STITCH: refine the cell size until the grid topology
        #    matches the glyph. All-quad, no band, no triangles.
        for level in range(3):                  # h, h/2, h/4
            hh = h / (2.0 ** level)
            for off in ((0.0, 0.0), (0.5, 0.0), (0.0, 0.5), (0.5, 0.5)):
                try:
                    best = _grid_attempt(group, hh, rim_loops,
                                         allow_band=False, offset=off,
                                         smoothing=smoothing)
                    h_used = hh
                    break
                except Exception:
                    continue
            if best is not None:
                break
        # 2) only if no level stitched: grid + welded earcut band
        if best is None:
            try:
                best = _grid_attempt(group, h, rim_loops, allow_band=True,
                                     smoothing=smoothing)
                h_used = h
            except Exception:
                best = None
        if best is None:
            best = _plain_group(group)            # hairline: bands only
        g_verts, g_faces, g_loops = best
        # filter zero slivers (collinear resample points) — invisible
        # but poison for subdivision and shading. Grid AND fallback.
        eps = (h_used * 0.01) ** 2
        g_faces = [f for f in g_faces
                   if len(f) == 4 or _face_area(g_verts, f) > eps]
        try:
            g_loops = _loops_from_faces(g_faces)
        except Exception:
            pass                    # keep the ring loops as a fallback
        base = len(verts)
        verts.extend(g_verts)
        faces.extend(tuple(base + i for i in f) for f in g_faces)
        loops.extend([base + i for i in lp] for lp in g_loops)
    return verts, faces, loops


def _weld_tvertices(verts, faces, band_rings):
    """Earcut drops collinear points: a straight stem resamples into many
    collinear contour points, and the grid border runs in straight
    stretches too. Earcut spans ONE long edge across them, so those
    points end up in no face at all — T-vertices. Geometrically the cap
    still closes (area balance stays perfect, flat mode looks fine), but
    topologically grid, band and contour are not connected: walls built
    on those points float free and the solid tears open.

    Every triangle edge that skips points of a ring is re-split here, so
    each ring segment becomes a real face edge."""
    ring_pos = {}
    for r, (_pts, idxs) in enumerate(band_rings):
        for k, i in enumerate(idxs):
            ring_pos.setdefault(i, (r, k, len(idxs)))

    def between(a, b):
        """Ring points strictly between a and b, if they are collinear
        on the segment a-b (else: an interior earcut diagonal)."""
        ra = ring_pos.get(a)
        rb = ring_pos.get(b)
        if ra is None or rb is None or ra[0] != rb[0]:
            return []
        r, ka, n = ra
        kb = rb[1]
        steps = (kb - ka) % n
        if steps <= 1 or steps >= n:
            return []
        idxs = band_rings[r][1]
        mid = [idxs[(ka + s) % n] for s in range(1, steps)]
        ax, ay = verts[a]
        bx, by = verts[b]
        dx, dy = bx - ax, by - ay
        dd = dx * dx + dy * dy
        if dd <= 0.0:
            return []
        tol = 1e-6 * dd
        for i in mid:
            px, py = verts[i]
            cross = (px - ax) * dy - (py - ay) * dx
            if cross * cross > tol * dd:
                return []                     # not collinear: real diagonal
            t = ((px - ax) * dx + (py - ay) * dy) / dd
            if not (0.0 < t < 1.0):
                return []
        return mid

    out = []
    for f in faces:
        if len(f) != 3:
            out.append(f)
            continue
        a, b, c = f
        poly = [a] + between(a, b) + [b] + between(b, c) + [c] + between(c, a)
        if len(poly) == 3:
            out.append(f)
            continue
        # Fan from the centroid: it lies inside the (convex) triangle, so
        # every sub-triangle keeps a positive area and every skipped ring
        # point becomes a real face corner. One pass, three between() calls
        # per triangle — the earlier stack version re-checked each new
        # sub-triangle and blew up into 500k calls on straight stems.
        cx = sum(verts[i][0] for i in poly) / len(poly)
        cy = sum(verts[i][1] for i in poly) / len(poly)
        ci = len(verts)
        verts.append((cx, cy))
        n = len(poly)
        for k in range(n):
            out.append((poly[k], poly[(k + 1) % n], ci))
    return out


def _loops_from_faces(faces):
    """Cap boundary rebuilt from the ACTUAL faces: an edge used by only
    one face is a boundary edge. Necessary because earcut silently drops
    collinear contour points (straight stems resample into many
    collinear points), so the resampled rings do NOT describe the real
    cap border. Walls built from those rings float free of the caps —
    that is what left solids open. Directions come from the face
    winding, so outer loops stay CCW and holes CW."""
    count = {}
    for f in faces:
        n = len(f)
        for i in range(n):
            a, b = f[i], f[(i + 1) % n]
            key = (a, b) if a < b else (b, a)
            count[key] = count.get(key, 0) + 1

    nxt = {}
    n_edges = 0
    for f in faces:
        n = len(f)
        for i in range(n):
            a, b = f[i], f[(i + 1) % n]
            key = (a, b) if a < b else (b, a)
            if count[key] == 1:
                if a in nxt:
                    raise ValueError('non-manifold cap border')
                nxt[a] = b
                n_edges += 1

    loops = []
    seen = set()
    for start in nxt:
        if start in seen:
            continue
        loop = [start]
        seen.add(start)
        cur = nxt[start]
        while cur != start:
            if cur in seen or cur not in nxt:
                raise ValueError('cap border does not close')
            loop.append(cur)
            seen.add(cur)
            cur = nxt[cur]
        if len(loop) >= 3:
            loops.append(loop)
    if sum(len(lp) for lp in loops) != n_edges:
        raise ValueError('cap border incomplete')
    return loops


def _polyline_length(chain):
    return sum(math.hypot(chain[i + 1][0] - chain[i][0],
                          chain[i + 1][1] - chain[i][1])
               for i in range(len(chain) - 1))


def _even_open(chain, count):
    """`count` points along an open polyline, evenly spaced by arc length,
    starting exactly at chain[0] (a corner) and stopping before the end
    point (which belongs to the next section)."""
    if count <= 1:
        return [chain[0]]
    total = _polyline_length(chain)
    if total <= 0.0:
        return [chain[0]] * count
    step = total / count
    out = []
    i = 0
    acc = 0.0
    for k in range(count):
        t = k * step
        while i < len(chain) - 2 and acc + math.hypot(
                chain[i + 1][0] - chain[i][0],
                chain[i + 1][1] - chain[i][1]) < t:
            acc += math.hypot(chain[i + 1][0] - chain[i][0],
                              chain[i + 1][1] - chain[i][1])
            i += 1
        x0, y0 = chain[i]
        x1, y1 = chain[i + 1]
        d = math.hypot(x1 - x0, y1 - y0) or 1.0
        f = (t - acc) / d
        out.append((x0 + (x1 - x0) * f, y0 + (y1 - y0) * f))
    return out


def _resample_count(ring, n, corner_cos=0.87):
    """Ring -> EXACTLY n points, evenly spaced by arc length, with sharp
    corners kept exactly. Even spacing alone would round off stem ends and
    serifs — a letter must not lose its corners."""
    pts = list(ring)
    m = len(pts)
    if m < 3 or n < 4:
        raise ValueError('ring too small to resample')

    corners = []
    for i in range(m):
        x0, y0 = pts[i - 1]
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % m]
        ax, ay = x1 - x0, y1 - y0
        bx, by = x2 - x1, y2 - y1
        la = math.hypot(ax, ay)
        lb = math.hypot(bx, by)
        if la <= 0.0 or lb <= 0.0:
            continue
        if (ax * bx + ay * by) / (la * lb) < corner_cos:
            corners.append(i)
    if len(corners) < 2 or len(corners) > n:
        corners = []                       # smooth ring (o, e): even spacing

    if not corners:
        closed = pts + [pts[0]]
        return _even_open(closed, n)

    sections = []
    for a in range(len(corners)):
        i0 = corners[a]
        i1 = corners[(a + 1) % len(corners)]
        chain = [pts[i0]]
        i = i0
        while i != i1:
            i = (i + 1) % m
            chain.append(pts[i])
        sections.append(chain)

    lens = [_polyline_length(c) for c in sections]
    total = sum(lens) or 1.0
    raw = [n * L / total for L in lens]
    counts = [max(1, int(r)) for r in raw]
    rest = n - sum(counts)
    order = sorted(range(len(raw)), key=lambda k: raw[k] - int(raw[k]),
                   reverse=True)
    k = 0
    while rest > 0:
        counts[order[k % len(order)]] += 1
        rest -= 1
        k += 1
    while rest < 0:
        big = sorted(range(len(counts)), key=lambda q: counts[q], reverse=True)
        moved = False
        for q in big:
            if counts[q] > 1:
                counts[q] -= 1
                rest += 1
                moved = True
                break
        if not moved:
            raise ValueError('cannot fit corners into %d points' % n)

    out = []
    for chain, c in zip(sections, counts):
        out.extend(_even_open(chain, c))
    if len(out) != n:
        raise ValueError('resample count mismatch')
    return out


def _earcut_band(verts, faces, node_vertex, rings, grid_loops, node_pos):
    """Transition band for glyphs whose grid topology does not match the
    outline. Same cells, earcut in the band, then T-vertices welded so the
    cap border stays a real face border (walls need that)."""
    ring_indices = []
    for ring in rings:
        idxs = []
        for p in ring:
            idxs.append(len(verts))
            verts.append(p)
        ring_indices.append(idxs)

    band_rings = [(ring, idxs) for ring, idxs in zip(rings, ring_indices)]
    for loop in grid_loops:
        pts = [node_pos(i, j) for (i, j) in loop]
        idxs = [node_vertex(i, j) for (i, j) in loop]
        band_rings.append((pts, idxs))

    for region in classify([pts for (pts, _i) in band_rings]):
        region_rings = [region['outer']] + region['holes']
        flat = []
        pool = []
        hole_starts = []
        count = 0
        for ri, pts in enumerate(region_rings):
            if ri > 0:
                hole_starts.append(count)
            pool.extend(_match_ring(pts, band_rings))
            for (x, y) in pts:
                flat.append(x)
                flat.append(y)
            count += len(pts)
        tris = earcut(flat, hole_starts or None, 2)
        for k in range(0, len(tris), 3):
            faces.append((pool[tris[k]], pool[tris[k + 1]],
                          pool[tris[k + 2]]))
    faces = _weld_tvertices(verts, faces, band_rings)
    return verts, faces, ring_indices


def _project_ring(ring, gpts, corner_cos=0.87):
    """Map the grid border points onto the contour by PROJECTION (nearest
    point on the outline), the way HOHQMesh puts boundary nodes on the
    curve — not by arc length. The grid border is a staircase: its length
    is distributed completely differently from the smooth contour, so an
    arc-length pairing shears the strip and the quads overlap (that is what
    threw p, e and y into the triangle fallback).

    Monotonicity is enforced afterwards, and sharp corners are snapped onto
    their exact position so stem ends and serifs stay crisp."""
    m = len(ring)
    cum = [0.0]
    for i in range(m):
        x0, y0 = ring[i]
        x1, y1 = ring[(i + 1) % m]
        cum.append(cum[-1] + math.hypot(x1 - x0, y1 - y0))
    total = cum[-1]
    if total <= 0.0:
        raise ValueError('degenerate ring')

    def at(t):
        t %= total
        lo, hi = 0, m
        while lo < hi - 1:                       # binary search
            k = (lo + hi) // 2
            if cum[k] <= t:
                lo = k
            else:
                hi = k
        x0, y0 = ring[lo]
        x1, y1 = ring[(lo + 1) % m]
        seg = cum[lo + 1] - cum[lo]
        f = 0.0 if seg <= 0 else (t - cum[lo]) / seg
        return (x0 + (x1 - x0) * f, y0 + (y1 - y0) * f)

    # Spatial buckets over the contour segments. Scanning all of them for
    # every grid node made the projection quadratic — the single biggest
    # cost of a cold evaluation.
    cell = max(total / float(m) * 4.0, 1e-9)
    buckets = {}
    for i in range(m):
        x0, y0 = ring[i]
        x1, y1 = ring[(i + 1) % m]
        bi0, bj0 = int(x0 // cell), int(y0 // cell)
        bi1, bj1 = int(x1 // cell), int(y1 // cell)
        for bi in range(min(bi0, bi1), max(bi0, bi1) + 1):
            for bj in range(min(bj0, bj1), max(bj0, bj1) + 1):
                buckets.setdefault((bi, bj), []).append(i)

    def _closest(px, py, seg_ids):
        best_d = None
        best_t = 0.0
        for i in seg_ids:
            x0, y0 = ring[i]
            x1, y1 = ring[(i + 1) % m]
            dx, dy = x1 - x0, y1 - y0
            dd = dx * dx + dy * dy
            if dd <= 0.0:
                continue
            u = ((px - x0) * dx + (py - y0) * dy) / dd
            u = 0.0 if u < 0.0 else (1.0 if u > 1.0 else u)
            qx, qy = x0 + dx * u, y0 + dy * u
            d = (px - qx) ** 2 + (py - qy) ** 2
            if best_d is None or d < best_d:
                best_d = d
                best_t = cum[i] + math.sqrt(dd) * u
        return best_d, best_t

    def project(px, py):
        bi, bj = int(px // cell), int(py // cell)
        rad = 1
        while rad < 64:
            seen = set()
            for a in range(bi - rad, bi + rad + 1):
                for b in range(bj - rad, bj + rad + 1):
                    seen.update(buckets.get((a, b), ()))
            best_d, best_t = _closest(px, py, seen)
            # only trust the hit once the searched radius provably covers it
            if best_d is not None and math.sqrt(best_d) <= (rad - 1) * cell:
                return best_t
            if best_d is not None and rad > 8:
                return best_t
            rad += 1
        return _closest(px, py, range(m))[1]

    n = len(gpts)
    step = total / float(n)
    raw = [project(px, py) for (px, py) in gpts]

    # Unroll into a monotone sequence. On a thin stroke the contour comes
    # close to itself, so a grid node can project onto the OPPOSITE side and
    # the parameter jumps backwards. Anchor each step to the expected
    # progress (one step per node) and pick the periodic copy nearest to it,
    # then clamp to a minimum advance — that keeps the strip from shearing
    # without discarding the projection.
    ts = [raw[0]]
    for k in range(1, n):
        expect = ts[-1] + step
        t = raw[k]
        t += total * round((expect - t) / total)
        if t < ts[-1] + step * 0.05:             # keep quads from collapsing
            t = ts[-1] + step * 0.05
        ts.append(t)

    span = ts[-1] - ts[0] + step                 # incl. the closing segment
    if span > total:                             # squeeze back onto one turn
        scale = total / span
        ts = [ts[0] + (t - ts[0]) * scale for t in ts]

    # Tangential relaxation: the staircase of the grid border projects onto
    # the contour with very uneven spacing, so the boundary quads come out
    # in wildly different widths — Catmull-Clark turns that into ripples on
    # round shapes. Even the spacing out ALONG the contour (the points never
    # leave the outline, so the letter shape is untouched).
    pinned = set()

    # snap sharp corners onto their exact parameter
    corners = []
    for i in range(m):
        x0, y0 = ring[i - 1]
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % m]
        ax, ay = x1 - x0, y1 - y0
        bx, by = x2 - x1, y2 - y1
        la = math.hypot(ax, ay)
        lb = math.hypot(bx, by)
        if la <= 0.0 or lb <= 0.0:
            continue
        if (ax * bx + ay * by) / (la * lb) < corner_cos:
            corners.append(cum[i])
    for ct in corners:
        c = ct
        while c < ts[0]:
            c += total
        if c > ts[-1]:
            continue
        k = min(range(n), key=lambda q: abs(ts[q] - c))
        lo = ts[k - 1] if k > 0 else ts[0] - step
        hi = ts[k + 1] if k < n - 1 else ts[-1] + step
        if lo < c < hi:
            ts[k] = c
            pinned.add(k)

    for _ in range(12):
        relaxed = list(ts)
        for k in range(n):
            if k in pinned:
                continue
            prev = ts[k - 1] if k > 0 else ts[-1] - total
            nxt = ts[k + 1] if k < n - 1 else ts[0] + total
            relaxed[k] = ts[k] + 0.5 * ((prev + nxt) * 0.5 - ts[k])
        ts = relaxed
    return [at(t) for t in ts]


def _relax_interior(verts, faces, fixed, iterations=8, factor=0.6):
    """Laplacian smoothing of the interior nodes — the step HOHQMesh runs
    after meshing and we were missing. The background grid leaves a
    staircase in the boundary layer; the quads jump between grid-aligned and
    projected, and Catmull-Clark renders that as bumps. Contour nodes stay
    fixed (the outline is exact), interior nodes relax towards the average of
    their neighbours. Any move that would flip or collapse a face is
    rejected, so the cap can never fold over itself."""
    nbrs = {}
    incident = {}
    for fi, f in enumerate(faces):
        n = len(f)
        for i in range(n):
            a, b = f[i], f[(i + 1) % n]
            nbrs.setdefault(a, set()).add(b)
            nbrs.setdefault(b, set()).add(a)
            incident.setdefault(a, []).append(fi)

    verts = list(verts)
    ext = max(max(p[0] for p in verts) - min(p[0] for p in verts),
              max(p[1] for p in verts) - min(p[1] for p in verts), 1.0)
    tiny = (ext * 1e-4) ** 2

    def area_ok(i, p):
        old = verts[i]
        verts[i] = p
        ok = True
        for fi in incident.get(i, ()):
            f = faces[fi]
            a = 0.0
            m = len(f)
            for k in range(m):
                x0, y0 = verts[f[k]]
                x1, y1 = verts[f[(k + 1) % m]]
                a += x0 * y1 - x1 * y0
            if a <= 0.0:
                ok = False
                break
        verts[i] = old
        return ok

    for _ in range(iterations):
        for i, nb in nbrs.items():
            if i in fixed or not nb:
                continue
            sx = sy = 0.0
            for j in nb:
                sx += verts[j][0]
                sy += verts[j][1]
            k = float(len(nb))
            px = verts[i][0] + factor * (sx / k - verts[i][0])
            py = verts[i][1] + factor * (sy / k - verts[i][1])
            # Tiny moves cannot flip a face — skipping the (expensive)
            # inversion check for them removes most of its calls.
            dx = px - verts[i][0]
            dy = py - verts[i][1]
            if dx * dx + dy * dy < tiny:
                verts[i] = (px, py)
            elif area_ok(i, (px, py)):
                verts[i] = (px, py)
    return verts


def _grid_group_quad(group, h, rim_loops=0, allow_band=True,
                     offset=(0.0, 0.0), smoothing=8):
    """Background grid + stitched boundary layer — all quads.

    HOHQMesh principle: the meshing starts from a uniform background grid;
    the step that matters is how grid and boundary curve are joined. We do
    NOT triangulate that transition (earcut produced fans, T-vertices and
    torn solids) — we stitch it: the contour is resampled to exactly as
    many points as the grid border has (corners preserved), start points
    are aligned, and both rings are joined 1:1 into a quad strip. The cap
    border is then the exact contour, and every face is a quad."""
    if group.get('presampled'):
        rings = [list(group['outer'])] + [list(hl) for hl in group['holes']]
    else:
        rings = [_resample(group['outer'], h)] \
            + [_resample(hl, h) for hl in group['holes']]
    outer, holes = rings[0], rings[1:]
    segs = _Segments(rings)
    scan = _Scanline(rings)

    xs = [p[0] for p in outer]
    ys = [p[1] for p in outer]
    # A stroke that is only ~2 cells wide often catches no cell simply
    # because the grid sits unfavourably across it. Shifting the grid is
    # free; halving the cell size would quadruple the polygon count.
    gx0 = min(xs) - offset[0] * h
    gy0 = min(ys) - offset[1] * h
    nx = int((max(xs) - gx0) / h) + 2
    ny = int((max(ys) - gy0) / h) + 2

    def node_pos(i, j):
        return (gx0 + i * h, gy0 + j * h)

    def is_in(fi, fj):
        return scan.inside(gx0 + fi * h, gy0 + fj * h)

    # The old safety margins (0.25h / 0.35h) existed so EARCUT would not
    # collapse in the transition band. The stitched path builds that layer
    # explicitly and needs no such margin — and the wide margin starved thin
    # strokes of cells, which forced a refinement to h/2 on nearly every
    # glyph and quadrupled the polygon count.
    node_clearance = h * 0.08
    _ok = {}

    def node_in(i, j):
        key = (i, j)
        v = _ok.get(key)
        if v is None:
            v = is_in(i, j) and segs.clear_of(
                gx0 + i * h, gy0 + j * h, node_clearance)
            _ok[key] = v
        return v

    cells = set()
    clearance = h * 0.12
    for i in range(nx):
        for j in range(ny):
            if not (node_in(i, j) and node_in(i + 1, j)
                    and node_in(i, j + 1) and node_in(i + 1, j + 1)):
                continue
            if not (is_in(i + 0.5, j) and is_in(i + 0.5, j + 1)
                    and is_in(i, j + 0.5) and is_in(i + 1, j + 0.5)
                    and is_in(i + 0.5, j + 0.5)):
                continue
            cx, cy = gx0 + (i + 0.5) * h, gy0 + (j + 0.5) * h
            if segs.clear_of(cx, cy, clearance):
                cells.add((i, j))
    cells = _remove_pinches(cells)
    if not cells:
        raise ValueError('no grid cells at this size')

    grid_loops = _boundary_loops(cells)
    _validate_loops(grid_loops)

    verts = []
    node_idx = {}

    def node_vertex(i, j):
        key = (i, j)
        v = node_idx.get(key)
        if v is None:
            v = node_idx[key] = len(verts)
            verts.append(node_pos(i, j))
        return v

    faces = []
    for (i, j) in sorted(cells):
        faces.append((node_vertex(i, j), node_vertex(i + 1, j),
                      node_vertex(i + 1, j + 1), node_vertex(i, j + 1)))

    # the grid must have the same topology as the contour, otherwise the
    # strip cannot be stitched (caller then refines h or falls back)
    gl = []
    for loop in grid_loops:
        pts = [node_pos(i, j) for (i, j) in loop]
        gl.append({'ij': loop, 'pts': pts, 'area': _signed_area(pts)})
    outer_gl = [g for g in gl if g['area'] > 0]
    hole_gl = [g for g in gl if g['area'] < 0]

    pairs = None
    if len(outer_gl) == 1 and len(hole_gl) == len(holes):
        pairs = [(outer, outer_gl[0])]
        for hl in holes:
            c = _centroid2(hl)
            match = None
            for g in hole_gl:
                if not g.get('taken') and _point_in_polygon(c, g['pts']):
                    match = g
                    break
            if match is None:
                pairs = None
                break
            match['taken'] = True
            pairs.append((hl, match))

    if pairs is None:
        # The grid is not homotopic to the glyph at this cell size: the rings
        # cannot be stitched 1:1. The caller first refines the cell size —
        # building the (expensive) welded earcut band here every time and
        # then throwing it away for the finer level was pure waste.
        if not allow_band:
            raise ValueError('grid topology differs from the glyph')
        return _earcut_band(verts, faces, node_vertex, rings, grid_loops,
                            node_pos)

    loops = []
    for ring, g in pairs:
        n = len(g['ij'])
        if n < 4:
            raise ValueError('grid loop too small')
        gidx = [node_vertex(i, j) for (i, j) in g['ij']]
        cpts = _project_ring(ring, g['pts'])

        cidx = []
        for p in cpts:
            cidx.append(len(verts))
            verts.append(p)

        # rim loops: the boundary layer is simply subdivided into several
        # contour-parallel quad rings (the old SDF iso-contour path built
        # its own band and no longer fits the stitched cap).
        rings_idx = [cidx]
        for r in range(1, int(rim_loops) + 1):
            f = r / float(int(rim_loops) + 1)
            mid = []
            for t in range(n):
                cx, cy = verts[cidx[t]]
                gx, gy = verts[gidx[t]]
                mid.append(len(verts))
                verts.append((cx + (gx - cx) * f, cy + (gy - cy) * f))
            rings_idx.append(mid)
        rings_idx.append(gidx)

        for a, b in zip(rings_idx, rings_idx[1:]):
            strip = [(a[t], a[(t + 1) % n], b[(t + 1) % n], b[t])
                     for t in range(n)]
            if sum(_signed_area([verts[i] for i in q]) for q in strip) < 0:
                strip = [(q[3], q[2], q[1], q[0]) for q in strip]
            faces.extend(strip)
        loops.append(cidx)

    fixed = set(i for lp in loops for i in lp)
    if smoothing > 0:
        verts = _relax_interior(verts, faces, fixed, iterations=int(smoothing))
    return verts, faces, loops


def _grid_attempt(group, h, rim_loops, allow_band=True,
                  offset=(0.0, 0.0), smoothing=8):
    """One grid attempt at cell size h, including both validation gates.
    Raises on any structural violation so the caller can refine the cell
    size or fall back to plain earcut caps."""
    g_verts, g_faces, g_loops = _grid_group_quad(
        group, h, min(max(int(rim_loops), 0), 3), allow_band, offset,
        smoothing)

    # area-balance self-check: the faces must cover exactly the area
    # enclosed by the cap's OWN border (its loops) — overlaps and gaps show
    # up as a mismatch. Measuring against the original outline instead was
    # wrong for the stitched path: it resamples the contour, turning every
    # arc into a chord, so round letters (o, e, p, O) missed the 0.2% mark
    # and were thrown into the triangle fallback even though they had
    # stitched perfectly.
    target = sum(_signed_area([g_verts[i] for i in lp]) for lp in g_loops)
    got = sum(_face_area(g_verts, f) for f in g_faces)
    if target > 0 and abs(got - target) > 0.002 * target:
        raise ValueError('area balance violated: %.1f%%'
                         % (100.0 * abs(got - target) / target))

    # definitive guarantee: the centroid of every band triangle must lie
    # inside the group (a net balance can hide overlap + gap).
    eps_c = (h * 0.01) ** 2
    for f in g_faces:
        if len(f) != 3:
            continue
        if _face_area(g_verts, f) < eps_c:
            continue
        cx = sum(g_verts[i][0] for i in f) / 3.0
        cy = sum(g_verts[i][1] for i in f) / 3.0
        if not _point_in_polygon((cx, cy), group['outer']) or any(
                _point_in_polygon((cx, cy), hl) for hl in group['holes']):
            raise ValueError('band triangle outside the group')
    return g_verts, g_faces, g_loops


def _ring_area(ring):
    s = 0.0
    n = len(ring)
    for i in range(n):
        x0, y0 = ring[i]
        x1, y1 = ring[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2.0


def _face_area(verts, f):
    s = 0.0
    n = len(f)
    for i in range(n):
        x0, y0 = verts[f[i]]
        x1, y1 = verts[f[(i + 1) % n]]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2.0


def _plain_group(group):
    """Fallback: earcut caps for a single group (like triangle mode).
    """
    verts = []
    faces = []
    loops = []
    flat = []
    hole_starts = []
    rings = [group['outer']] + group['holes']
    for ri, ring in enumerate(rings):
        if ri > 0:
            hole_starts.append(len(verts))
        idxs = []
        for p in ring:
            idxs.append(len(verts))
            verts.append(p)
            flat.append(p[0])
            flat.append(p[1])
        loops.append(idxs)
    tris = earcut(flat, hole_starts or None, 2)
    for k in range(0, len(tris), 3):
        faces.append((tris[k], tris[k + 1], tris[k + 2]))
    return verts, faces, loops


def _grid_group(group, h):
        verts = []
        faces = []
        loops = []
        node_idx = {}
        if group.get('presampled'):
            rings = [list(group['outer'])] \
                + [list(hole) for hole in group['holes']]
        else:
            rings = [_resample(group['outer'], h)] \
                + [_resample(hole, h) for hole in group['holes']]
        outer, holes = rings[0], rings[1:]
        segs = _Segments(rings)

        xs = [p[0] for p in outer]
        ys = [p[1] for p in outer]
        gx0, gy0 = min(xs), min(ys)
        nx = int((max(xs) - gx0) / h) + 1
        ny = int((max(ys) - gy0) / h) + 1

        def node_pos(i, j):
            return (gx0 + i * h, gy0 + j * h)

        scan = _Scanline(rings)

        def is_in(fi, fj):
            """fi/fj may be half-integers (edge midpoints, centre)."""
            return scan.inside(gx0 + fi * h, gy0 + fj * h)

        # ROOT FIX (y/v/A artifacts): corner nodes need their own
        # safety clearance to the contour. Nodes practically ON the
        # contour (distance ~0) break earcut's hole bridging
        # in the transition band -> fans across the notch. With
        # >= 0.25h clearance of all loop nodes the band is everywhere
        # "fat" enough and earcut reliable.
        node_clearance = h * 0.25
        _node_ok = {}

        def node_in(i, j):
            key = (i, j)
            ok = _node_ok.get(key)
            if ok is None:
                ok = is_in(i, j) and segs.clear_of(
                    gx0 + i * h, gy0 + j * h, node_clearance)
                _node_ok[key] = ok
            return ok

        # a cell becomes a quad when 4 corners (with node clearance) + 4
        # midpoints + centre lie inside AND the centre keeps a safety
        # clearance to the contour.
        cells = set()
        clearance = h * 0.35
        for i in range(nx):
            for j in range(ny):
                if not (node_in(i, j) and node_in(i + 1, j)
                        and node_in(i, j + 1) and node_in(i + 1, j + 1)):
                    continue
                if not (is_in(i + 0.5, j) and is_in(i + 0.5, j + 1)
                        and is_in(i, j + 0.5) and is_in(i + 1, j + 0.5)
                        and is_in(i + 0.5, j + 0.5)):
                    continue
                cx, cy = gx0 + (i + 0.5) * h, gy0 + (j + 0.5) * h
                if segs.clear_of(cx, cy, clearance):
                    cells.add((i, j))
        cells = _remove_pinches(cells)


        def node_vertex(i, j):
            key = (i, j)
            idx = node_idx.get(key)
            if idx is None:
                idx = node_idx[key] = len(verts)
                verts.append(node_pos(i, j))
            return idx

        # 1) interior quads (CCW -> +Z)
        for (i, j) in sorted(cells):
            faces.append((node_vertex(i, j), node_vertex(i + 1, j),
                          node_vertex(i + 1, j + 1), node_vertex(i, j + 1)))

        # 2) contour loops into the vertex pool
        ring_indices = []
        for ring in rings:
            idxs = []
            for p in ring:
                idxs.append(len(verts))
                verts.append(p)
            ring_indices.append(idxs)
            loops.append(idxs)

        # 3) band: classify all rings (contours + grid loops),
        #    earcut the groups. Grid loop points reference the
        #    existing grid nodes.
        band_rings = []      # (point list, index list)
        for ring, idxs in zip(rings, ring_indices):
            band_rings.append((ring, idxs))
        grid_loops = _boundary_loops(cells)
        _validate_loops(grid_loops)
        for loop in grid_loops:
            pts = [node_pos(i, j) for (i, j) in loop]
            idxs = [node_vertex(i, j) for (i, j) in loop]
            band_rings.append((pts, idxs))

        for region in classify([pts for (pts, _idx) in band_rings]):
            region_rings = [region['outer']] + region['holes']
            flat = []
            pool = []
            hole_starts = []
            count = 0
            for ri, pts in enumerate(region_rings):
                if ri > 0:
                    hole_starts.append(count)
                # map the point list back to the original indices
                src = _match_ring(pts, band_rings)
                pool.extend(src)
                for (x, y) in pts:
                    flat.append(x)
                    flat.append(y)
                count += len(pts)
            tris = earcut(flat, hole_starts or None, 2)
            for k in range(0, len(tris), 3):
                faces.append((pool[tris[k]], pool[tris[k + 1]],
                              pool[tris[k + 2]]))
        faces = _weld_tvertices(verts, faces, band_rings)
        return verts, faces, loops




def _signed_area(ring):
    s = 0.0
    n = len(ring)
    for i in range(n):
        x0, y0 = ring[i]
        x1, y1 = ring[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return s / 2.0


def _centroid2(ring):
    n = max(len(ring), 1)
    return (sum(p[0] for p in ring) / n, sum(p[1] for p in ring) / n)


def _grid_group_rim(group, h, rim_loops):
    """Contour rim loops (qFont-inspired): rim_loops quad rings parallel
    to the silhouette (isocontours of the group SDF at distance k*h),
    then the normal grid fills the interior. Topology changes (thin
    strokes: an inset vanishes or splits) bail to the last stable
    level; any error falls back to the rim-less grid. The caller's
    area-balance and centroid gates validate the combined result.
    """
    from .morphing import _rasterize_sdf, _marching_squares

    rings0 = [_resample(group['outer'], h)] \
        + [_resample(hole, h) for hole in group['holes']]
    counts = [len(r) for r in rings0]
    pts = [p for r in rings0 for p in r]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 1.0)
    win = span * 1.2 + 2.0
    # SDF cell small enough to resolve the rim width h
    res = int(min(max(win / (h * 0.5), 64), 240))
    cell = win / (res - 2)
    x0 = (min(xs) + max(xs)) / 2.0 - win / 2.0
    y0 = (min(ys) + max(ys)) / 2.0 - win / 2.0
    sdf = _rasterize_sdf([group['outer']] + list(group['holes']),
                         res, x0, y0, cell)

    chains = [[r] for r in rings0]           # per ring: level chain
    levels_ok = 0
    for k in range(1, rim_loops + 1):
        iso = _marching_squares(sdf, level=-(k * h) / cell)
        min_area = (2.0 * h) ** 2
        iso = [r for r in iso if abs(_signed_area(r)) > min_area]
        outer_iso = [r for r in iso if _signed_area(r) > 0]
        hole_iso = [r for r in iso if _signed_area(r) < 0]
        if len(outer_iso) != 1 or len(hole_iso) != len(group['holes']):
            break                             # topology change: bail
        ordered = [outer_iso[0]]
        used = set()
        ok = True
        for hi in range(1, len(chains)):
            cx, cy = _centroid2(chains[hi][-1])
            best = None
            best_d = None
            for idx, r in enumerate(hole_iso):
                if idx in used:
                    continue
                rx, ry = _centroid2(r)
                d = (rx - cx) ** 2 + (ry - cy) ** 2
                if best_d is None or d < best_d:
                    best, best_d = idx, d
            if best is None:
                ok = False
                break
            used.add(best)
            ordered.append(hole_iso[best])
        if not ok:
            break
        for ci, iso_ring in enumerate(ordered):
            prev = chains[ci][-1]
            if _signed_area(iso_ring) * _signed_area(prev) < 0:
                iso_ring = list(reversed(iso_ring))
            ring = _align_start_local(prev, _resample_n_local(
                iso_ring, counts[ci]))
            chains[ci].append(ring)
        levels_ok = k

    verts = []
    faces = []
    vidx = {}

    def vid(p):
        key = (round(p[0], 6), round(p[1], 6))
        if key not in vidx:
            vidx[key] = len(verts)
            verts.append((key[0], key[1]))
        return vidx[key]

    for chain in chains:
        for k in range(levels_ok):
            a, b = chain[k], chain[k + 1]
            n = len(a)
            for i in range(n):
                q = (a[i], a[(i + 1) % n], b[(i + 1) % n], b[i])
                if _signed_area(q) < 0:
                    q = tuple(reversed(q))
                faces.append(tuple(vid(p) for p in q))

    inner = {'outer': [(round(p[0], 6), round(p[1], 6))
                       for p in chains[0][levels_ok]],
             'holes': [[(round(p[0], 6), round(p[1], 6)) for p in c[levels_ok]]
                       for c in chains[1:]],
             'presampled': True}
    g_verts, g_faces, g_loops = _grid_group(inner, h)
    base = {}
    for gi, p in enumerate(g_verts):
        base[gi] = vid(p)
    faces.extend(tuple(base[i] for i in f) for f in g_faces)

    # wall loops = OUTER contour (level 0), same as without rims
    loops = [[vid(p) for p in chain[0]] for chain in chains]
    return verts, faces, loops


def _resample_n_local(ring, n):
    from .morphing import _resample_n
    return _resample_n(ring, n)


def _align_start_local(ref, ring):
    from .morphing import _align_start
    return _align_start(ref, ring)


def _match_ring(pts, band_rings):
    """classify() may reverse rings — find the original index list and
    return it in the same order.
    """
    for (src_pts, idxs) in band_rings:
        if len(src_pts) != len(pts):
            continue
        if src_pts == pts:
            return idxs
        if src_pts == list(reversed(pts)):
            return list(reversed(idxs))
    raise RuntimeError('band ring cannot be matched')


def midpoint_split(verts, faces, loops):
    """One Catmull-Clark topology step: every n-gon -> n quads. Loops
    receive the edge midpoints (T-vertex-free for solid walls).
    """
    verts = list(verts)
    mid = {}

    def midpoint(a, b):
        key = (a, b) if a < b else (b, a)
        idx = mid.get(key)
        if idx is None:
            xa, ya = verts[a]
            xb, yb = verts[b]
            idx = mid[key] = len(verts)
            verts.append(((xa + xb) / 2.0, (ya + yb) / 2.0))
        return idx

    new_faces = []
    for face in faces:
        n = len(face)
        cx = sum(verts[i][0] for i in face) / n
        cy = sum(verts[i][1] for i in face) / n
        center = len(verts)
        verts.append((cx, cy))
        mids = [midpoint(face[i], face[(i + 1) % n]) for i in range(n)]
        for i in range(n):
            new_faces.append((face[i], mids[i], center, mids[i - 1]))

    new_loops = []
    for loop in loops:
        out = []
        m = len(loop)
        for i in range(m):
            out.append(loop[i])
            out.append(midpoint(loop[i], loop[(i + 1) % m]))
        new_loops.append(out)

    return verts, new_faces, new_loops
