# -*- coding: utf-8 -*-
"""outlines.py — glyph contours: flattening + outer/hole
classification. FlattenPen converts bezier contours (quadratic:
TrueType, cubic: CFF) adaptively into polylines.
"""

from fontTools.pens.basePen import BasePen


class FlattenPen(BasePen):
    """Collects closed contours as point lists [(x, y), ...]."""

    def __init__(self, glyph_set, tolerance):
        BasePen.__init__(self, glyph_set)
        self.tolerance = max(tolerance, 1e-6)
        self.contours = []
        self._pts = None

    # BasePen calls _moveTo/_lineTo/_curveToOne/_qCurveToOne/_closePath.
    def _moveTo(self, p0):
        self._pts = [p0]

    def _lineTo(self, p1):
        self._pts.append(p1)

    def _segments_for(self, *pts):
        """Segment count from the control polygon length relative to tolerance."""
        length = 0.0
        for a, b in zip(pts, pts[1:]):
            length += ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
        n = int((length / self.tolerance) ** 0.5) + 2
        return min(max(n, 2), 64)

    def _qCurveToOne(self, p1, p2):
        p0 = self._getCurrentPoint()
        n = self._segments_for(p0, p1, p2)
        for i in range(1, n + 1):
            t = i / float(n)
            mt = 1.0 - t
            x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
            y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
            self._pts.append((x, y))

    def _curveToOne(self, p1, p2, p3):
        p0 = self._getCurrentPoint()
        n = self._segments_for(p0, p1, p2, p3)
        for i in range(1, n + 1):
            t = i / float(n)
            mt = 1.0 - t
            a = mt * mt * mt
            b = 3 * mt * mt * t
            c = 3 * mt * t * t
            d = t * t * t
            x = a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0]
            y = a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]
            self._pts.append((x, y))

    def _closePath(self):
        pts = self._pts
        self._pts = None
        if pts is None:
            return
        # remove duplicate end point (closePath closes implicitly)
        if len(pts) > 1 and _close(pts[0], pts[-1]):
            pts.pop()
        # thin out degenerate / consecutive duplicate points
        clean = [pts[0]]
        for p in pts[1:]:
            if not _close(clean[-1], p):
                clean.append(p)
        if len(clean) >= 3:
            self.contours.append(clean)

    _endPath = _closePath


def _close(a, b, eps=1e-9):
    return abs(a[0] - b[0]) < eps and abs(a[1] - b[1]) < eps


def _signed_area(contour):
    s = 0.0
    n = len(contour)
    for i in range(n):
        x0, y0 = contour[i]
        x1, y1 = contour[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return s / 2.0


def _point_in_polygon(pt, contour):
    """Ray casting, robust enough for glyph contours."""
    x, y = pt
    inside = False
    n = len(contour)
    for i in range(n):
        x0, y0 = contour[i]
        x1, y1 = contour[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            t = (y - y0) / (y1 - y0)
            if x < x0 + t * (x1 - x0):
                inside = not inside
    return inside


def classify(contours):
    """Contours -> list of groups {'outer': [...], 'holes': [[...]]}.

    Nesting depth via containment test (test point = first vertex).
    Even depth = outer shape, odd = hole; parent = the containing
    ring one level up.
    """
    n = len(contours)
    if n == 0:
        return []

    areas = [abs(_signed_area(c)) for c in contours]
    containers = [[] for _ in range(n)]
    for i in range(n):
        pt = contours[i][0]
        for j in range(n):
            if i != j and areas[j] >= areas[i] \
                    and _point_in_polygon(pt, contours[j]):
                containers[i].append(j)

    groups = []
    outer_group = {}
    order = sorted(range(n), key=lambda k: -areas[k])   # large → small
    for i in order:
        depth = len(containers[i])
        if depth % 2 == 0:                               # outer shape
            outer = _oriented(contours[i], ccw=True)
            outer_group[i] = len(groups)
            groups.append({'outer': outer, 'holes': []})
        else:                                            # hole
            parent = min(containers[i], key=lambda j: areas[j])
            gi = outer_group.get(parent)
            if gi is None:      # parent itself a hole (depth 2+): ring in ring
                # -> the hole belongs to the next outer shape above
                grand = [j for j in containers[i] if j in outer_group]
                if not grand:
                    continue
                gi = outer_group[min(grand, key=lambda j: areas[j])]
            groups[gi]['holes'].append(_oriented(contours[i], ccw=False))
    return groups


def _oriented(contour, ccw):
    if (_signed_area(contour) > 0) != ccw:
        return list(reversed(contour))
    return contour


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

_CACHE = {}


def glyph_groups(face, glyph_name, tolerance_rel=0.003):
    """Classified contour groups in FONT UNITS (cached scale-free).

    tolerance_rel: chord error relative to cap height (0.003 ≈ fine).
    """
    tol_units = max(face.cap_height * tolerance_rel, 0.5)
    key = (face.path, glyph_name, round(tol_units, 3))
    cached = _CACHE.get(key)
    if cached is not None:
        return cached

    pen = FlattenPen(face.glyph_set, tol_units)
    try:
        face.glyph_set[glyph_name].draw(pen)
    except KeyError:
        pen.contours = [_notdef_box(face)]
    groups = classify(pen.contours)
    _CACHE[key] = groups
    return groups


def _notdef_box(face):
    """Tofu box in case even .notdef is missing."""
    w = face.upem * 0.5
    h = face.cap_height
    return [(0, 0), (w, 0), (w, h), (0, h)]


def cache_stats():
    return {'entries': len(_CACHE)}
