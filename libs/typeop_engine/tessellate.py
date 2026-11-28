# -*- coding: utf-8 -*-
"""tessellate.py — caps (earcut, with holes), optional extrusion with
quad walls; grid caps and rim loops are delegated to gridcaps.
"""

from earcut.earcut import earcut

from .outlines import glyph_groups


class Fragment(object):
    """Geometry of a placed glyph in scene coordinates."""
    __slots__ = ('placed', 'vertices', 'triangles', 'contour_loops',
                 'border', 'z_offset', 'z_map')

    def __init__(self, placed):
        self.placed = placed
        self.vertices = []       # [(x, y)] — 2D, cap plane
        self.triangles = []      # [(i0, i1, i2)] indices into vertices
        self.contour_loops = []  # [[i, i, ...]] border loops (for walls/creases)
        self.border = []         # directed cap border edges (walls) — cached
        self.z_offset = 0.0      # uniform Z offset (curve/effector)
        self.z_map = None        # optional: Z PER VERTEX (3D rotations)


# cache: (font, glyph, params) -> (verts_fontunits, faces, loops).
# tessellation is placement-independent (affine transforms keep
# the topology) — so it runs ONCE per glyph, not per
# instance. This is the core performance contract.
_TESS_CACHE = {}


def _ngon_group(group):
    """One n-gon per group. Holes are bridged into the outer ring
    (keyhole): the bridge is walked out and back over the SAME two point
    indices, so that edge is used twice and is therefore not a border
    edge — it gets no wall in solid mode."""
    ring = [(p, 'o') for p in group['outer']]
    for hole in group['holes']:
        best = None
        for i, ((ax, ay), _t) in enumerate(ring):
            for j, (bx, by) in enumerate(hole):
                d = (ax - bx) ** 2 + (ay - by) ** 2
                if best is None or d < best[0]:
                    best = (d, i, j)
        _d, i, j = best
        bridge = [(p, 'h') for p in hole[j:]] + [(p, 'h') for p in hole[:j]]
        ring = (ring[:i + 1] + bridge + [bridge[0]] + ring[i:])
    return ring


def _glyph_tessellation(face, glyph_name, tolerance_rel=0.003,
                        cap_mode=0, grid_density=24.0, force_quads=False,
                        rim_loops=0, tri_density=0.0, smoothing=8):
    key = (face.path, glyph_name, tolerance_rel,
           cap_mode, round(grid_density, 2), bool(force_quads),
           int(rim_loops), round(tri_density, 2), int(smoothing))
    cached = _TESS_CACHE.get(key)
    if cached is not None:
        return cached

    groups = glyph_groups(face, glyph_name, tolerance_rel)

    if cap_mode == 0 and tri_density > 0.0:
        # Triangle caps WITH a density: earcut alone gives long slivers and
        # no way to control resolution. Reuse the even background mesher and
        # triangulate its faces — evenly sized triangles, no T-vertices.
        try:
            from .gridcaps import grid_tessellate
            verts, faces, loops = grid_tessellate(groups, face.cap_height,
                                                  tri_density)
            tris = []
            for f in faces:
                if len(f) == 3:
                    tris.append(f)
                else:
                    tris.append((f[0], f[1], f[2]))
                    tris.append((f[0], f[2], f[3]))
            result = (verts, tris, loops, _border_edges(tris))
            _TESS_CACHE[key] = result
            return result
        except Exception:
            import traceback as _tb
            print('[typeop_engine] triangle density fallback for %r: %s'
                  % (glyph_name, _tb.format_exc()))

    if cap_mode == 1:
        # grid caps; on any per-glyph error fall
        # back to triangle caps instead of a gap in the text.
        try:
            from .gridcaps import grid_tessellate, midpoint_split
            verts, faces, loops = grid_tessellate(groups, face.cap_height,
                                                  grid_density,
                                                  rim_loops=rim_loops,
                                                  smoothing=smoothing)
            # Only split when triangles are actually left: on a glyph that
            # stitched into an all-quad cap, midpoint_split would just
            # quadruple the polygon count for nothing.
            if force_quads and any(len(f) == 3 for f in faces):
                verts, faces, loops = midpoint_split(verts, faces, loops)
            result = (verts, faces, loops, _border_edges(faces))
            _TESS_CACHE[key] = result
            return result
        except Exception:
            import traceback as _tb
            print('[typeop_engine] grid cap fallback for %r: %s'
                  % (glyph_name, _tb.format_exc()))

    if cap_mode == 2:
        # n-gon caps: one polygon per group, ready for the modeller's own
        # subdivision. Holes are keyholed into the outer ring.
        verts = []
        faces = []
        loops = []
        for group in groups:
            base = len(verts)
            ring = _ngon_group(group)
            face_idx = []
            pos = {}
            for (p, _kind) in ring:
                k = (round(p[0], 6), round(p[1], 6))
                i = pos.get(k)
                if i is None:
                    i = pos[k] = len(verts)
                    verts.append(p)
                face_idx.append(i)
            if len(face_idx) >= 3:
                faces.append(tuple(face_idx))
            n_out = len(group['outer'])
            loops.append([base + i for i in range(n_out)])
        result = (verts, faces, loops, _border_edges(faces))
        _TESS_CACHE[key] = result
        return result

    verts = []
    triangles = []
    loops = []
    for group in groups:
        base = len(verts)
        flat = []
        rings = [group['outer']] + group['holes']
        hole_indices = []
        count = 0
        for ri, ring in enumerate(rings):
            if ri > 0:
                hole_indices.append(count)
            loop = []
            for (gx, gy) in ring:
                loop.append(base + count)
                verts.append((gx, gy))
                flat.append(gx)
                flat.append(gy)
                count += 1
            loops.append(loop)
        tris = earcut(flat, hole_indices or None, 2)
        for k in range(0, len(tris), 3):
            triangles.append((base + tris[k], base + tris[k + 1],
                              base + tris[k + 2]))

    result = (verts, triangles, loops, _border_edges(triangles))
    _TESS_CACHE[key] = result
    return result


def tessellate_glyph(placed, tolerance_rel=0.003, cap_mode=0,
                     grid_density=24.0, force_quads=False, rim_loops=0,
                     tri_density=0.0, smoothing=8):
    """PlacedGlyph → Fragment. Contours and tessellation from the cache,
    per instance only the affine transform into scene coordinates.
    Fragment.triangles holds mixed tri/quad faces in grid mode."""
    verts, triangles, loops, border = _glyph_tessellation(
        placed.font, placed.glyph, tolerance_rel, cap_mode, grid_density,
        force_quads, rim_loops, tri_density, smoothing)
    frag = Fragment(placed)
    frag.z_offset = 0.0
    s = placed.scale
    ox, oy = placed.x, placed.y
    frag.vertices = [(ox + gx * s, oy + gy * s) for (gx, gy) in verts]
    frag.triangles = triangles       # shared, read-only
    frag.contour_loops = loops       # shared, read-only
    frag.border = border             # shared, read-only (cached)
    return frag


def tessellate_morph_fragment(placed, face_b, glyph_b, amount,
                              method=0, res=72, target_rel=1.0):
    """PlacedGlyph -> fragment with the morph in-between state. Always
    triangle caps (a grid on constantly changing contours would be
    too expensive per frame). face_b/glyph_b = None morphs into
    nothing; target_rel scales the target state (size factor).
    """
    from .morphing import tessellate_morph
    verts, triangles, loops = tessellate_morph(
        placed.font, placed.glyph, face_b, glyph_b, amount,
        target_rel=target_rel,
        method=method, res=res)
    frag = Fragment(placed)
    frag.z_offset = 0.0
    s = placed.scale
    ox, oy = placed.x, placed.y
    frag.vertices = [(ox + gx * s, oy + gy * s) for (gx, gy) in verts]
    frag.triangles = triangles
    frag.contour_loops = loops
    return frag


def tess_cache_stats():
    return {'entries': len(_TESS_CACHE)}


def _border_edges(faces):
    """Directed border edges of a cap: edges used by exactly one face,
    oriented as that face winds them (outer CCW, holes CW) — so walls
    keep facing outwards."""
    count = {}
    for f in faces:
        n = len(f)
        for i in range(n):
            a, b = f[i], f[(i + 1) % n]
            key = (a, b) if a < b else (b, a)
            count[key] = count.get(key, 0) + 1
    out = []
    for f in faces:
        n = len(f)
        for i in range(n):
            a, b = f[i], f[(i + 1) % n]
            key = (a, b) if a < b else (b, a)
            if count[key] == 1:
                out.append((a, b))
    return out


# ---------------------------------------------------------------------------
# Block transform — the LAST step of the chain
#   layout (local) -> tessellation -> effectors/morph/scatter -> TRANSFORM
# The cache comment above is what permits this: affine transforms
# leave the topology untouched, it is pure vertex math.
# ---------------------------------------------------------------------------

def _spans(fragments, verts, copies, counts):
    """(fragment, start index, count) for every vertex block.

    build_mesh stores the points PER FRAGMENT (front block, back block,
    next fragment) — the same order all map builders
    rely on. `counts` overrides the computation for
    payloads with a different point count (point mode: one point per fragment).
    """
    pos = 0
    total = len(verts)
    for i, frag in enumerate(fragments):
        n = counts[i] if counts is not None else len(frag.vertices) * copies
        if pos + n > total:
            break                      # defensive: never past the end
        yield frag, pos, n
        pos += n


def apply_block_transforms(fragments, verts, copies=1, counts=None):
    """Applies the matrix of the owning paragraph to finished 3D vertices.
    `verts` is changed IN PLACE; returns the number of moved
    fragments (0 = no block had a matrix, nothing touched).

    The matrix transforms column vectors, p' = M*p, translation in
    [3], [7], [11]. The last row is ignored.
    """
    if not fragments or not verts:
        return 0
    from .layout import block_transform
    moved = 0
    for frag, pos, n in _spans(fragments, verts, copies, counts):
        m = block_transform(frag.placed)
        if m is None:
            continue
        (m00, m01, m02, m03,
         m10, m11, m12, m13,
         m20, m21, m22, m23) = m[:12]
        for k in range(pos, pos + n):
            x, y, z = verts[k]
            verts[k] = (m00 * x + m01 * y + m02 * z + m03,
                        m10 * x + m11 * y + m12 * z + m13,
                        m20 * x + m21 * y + m22 * z + m23)
        moved += 1
    return moved


def rotate_block_offsets(fragments, offsets, copies=1, counts=None):
    """The same for VECTORS (morph/scatter offsets): only the 3x3 part,
    without translation.

    A morph offset is a displacement that Modo adds to the FINISHED,
    i.e. already transformed point. If it stayed in local
    space, a rotated label would fly off during scatter in a direction
    unrelated to its own plane. Baking still happens
    locally (before the matrix) — here the result is merely rotated along.
    """
    if not fragments or not offsets:
        return 0
    from .layout import block_transform
    moved = 0
    for frag, pos, n in _spans(fragments, offsets, copies, counts):
        m = block_transform(frag.placed)
        if m is None:
            continue
        (m00, m01, m02, _t0,
         m10, m11, m12, _t1,
         m20, m21, m22, _t2) = m[:12]
        for k in range(pos, pos + n):
            x, y, z = offsets[k]
            offsets[k] = (m00 * x + m01 * y + m02 * z,
                          m10 * x + m11 * y + m12 * z,
                          m20 * x + m21 * y + m22 * z)
        moved += 1
    return moved


# ---------------------------------------------------------------------------
# Rigid transform per fragment OR per group (word/line/block)
#
# Up to 0.38.0 every effector rotated each fragment about ITS own pivot —
# one letter. "Rotate line" thus made every letter of the line spin
# in place instead of rotating the line as a body. The pivot
# is therefore its own axis now: group, compute ONE pivot for the
# group, apply the same matrix to all members.
# ---------------------------------------------------------------------------

# pivot units (channel modPivot/fxPivot)
UNIT_CHARACTER = 0
UNIT_WORD = 1
UNIT_LINE = 2
UNIT_BLOCK = 3
UNIT_ALL = 4

_MISSING = object()


def group_indices(fragments, unit):
    """Stable group index per fragment.

    Stable means: the same text yields the same numbers across all frames.
    Hence NOT id(paragraph) for blocks — that would be new per evaluation
    and make every seed-stable randomness flicker. Instead counting happens
    in document order, which the fragments already come in.
    """
    unit = int(unit)
    if unit == UNIT_WORD:
        return [f.placed.word_index for f in fragments]
    if unit == UNIT_LINE:
        return [f.placed.line_index for f in fragments]
    if unit == UNIT_BLOCK:
        out = []
        cur = -1
        last = _MISSING
        for f in fragments:
            para = getattr(f.placed, 'para', None)
            if para is not last:
                cur += 1
                last = para
            out.append(cur)
        return out
    if unit == UNIT_ALL:
        return [0] * len(fragments)
    return [f.placed.char_index for f in fragments]      # UNIT_CHARACTER


def group_fragments(fragments, unit):
    """[(group_index, [fragment, ...]), ...] in document order."""
    keys = group_indices(fragments, unit)
    order = []
    buckets = {}
    for key, frag in zip(keys, fragments):
        bucket = buckets.get(key)
        if bucket is None:
            bucket = buckets[key] = []
            order.append(key)
        bucket.append(frag)
    return [(k, buckets[k]) for k in order]


def group_pivot(frags):
    """(x, y, z) — centre of the group's UNITED bounding box.

    For a single fragment exactly the old fragment pivot, so
    the character unit stays bit-identical to the previous behaviour.
    """
    xs_lo = ys_lo = None
    xs_hi = ys_hi = None
    z_sum = 0.0
    for frag in frags:
        for (x, y) in frag.vertices:
            if xs_lo is None:
                xs_lo = xs_hi = x
                ys_lo = ys_hi = y
            else:
                if x < xs_lo:
                    xs_lo = x
                elif x > xs_hi:
                    xs_hi = x
                if y < ys_lo:
                    ys_lo = y
                elif y > ys_hi:
                    ys_hi = y
        z_sum += frag.z_offset
    if xs_lo is None:
        return (0.0, 0.0, 0.0)
    return ((xs_lo + xs_hi) / 2.0, (ys_lo + ys_hi) / 2.0,
            z_sum / float(len(frags)))


def rigid_transform(frag, a, ox, oy, oz, rot, scl, rx=0.0, ry=0.0,
                    pivot=None):
    """Rigid transform about the pivot, amount a — shared between
    the built-in effector and the modifier stack (additive).

    scl: (sx, sy, sz) percentages, where 1.0 is neutral — OR a
    scalar, and that is a DELTA: 0.0 is neutral, a scalar of 1.0
    doubles. Two conventions in one argument, grown historically
    and only documented here, not straightened out (callers pass
    tuples without exception). rot = Z;
    rx/ry are real 3D rotations: they produce per-vertex Z (z_map) —
    the card flip. Order X, Y, Z.

    pivot: (px, py) or (px, py, pz) of a SHARED pivot point. None =
    the fragment's own pivot (behaviour up to 0.38.0). The Z pivot stays
    0 as before — rotation happens in the label's plane.
    """
    import math
    if pivot is None:
        xs = [p[0] for p in frag.vertices]
        ys = [p[1] for p in frag.vertices]
        px = (min(xs) + max(xs)) / 2.0
        py = (min(ys) + max(ys)) / 2.0
    else:
        px, py = pivot[0], pivot[1]
    if isinstance(scl, tuple):
        fx_ = 1.0 + (scl[0] - 1.0) * a
        fy_ = 1.0 + (scl[1] - 1.0) * a
        fz_ = 1.0 + (scl[2] - 1.0) * a
    else:
        fx_ = fy_ = fz_ = 1.0 + scl * a
    dx, dy, dz = ox * a, oy * a, oz * a
    zm = frag.z_map
    need_3d = (rx != 0.0 or ry != 0.0 or zm is not None)
    if not need_3d:
        ang = rot * a
        ca, sa = math.cos(ang), math.sin(ang)
        frag.vertices = [
            (px + ((x - px) * fx_ * ca - (y - py) * fy_ * sa) + dx,
             py + ((x - px) * fx_ * sa + (y - py) * fy_ * ca) + dy)
            for (x, y) in frag.vertices]
        frag.z_offset += dz
        return
    cx_ = math.cos(rx * a); sx_ = math.sin(rx * a)
    cy_ = math.cos(ry * a); sy_ = math.sin(ry * a)
    cz_ = math.cos(rot * a); sz_ = math.sin(rot * a)
    new_v = []
    new_z = []
    for i, (x, y) in enumerate(frag.vertices):
        lx_ = (x - px) * fx_
        ly_ = (y - py) * fy_
        lz_ = (zm[i] if zm is not None else 0.0) * fz_
        # X rotation
        ly_, lz_ = ly_ * cx_ - lz_ * sx_, ly_ * sx_ + lz_ * cx_
        # Y rotation
        lx_, lz_ = lx_ * cy_ + lz_ * sy_, -lx_ * sy_ + lz_ * cy_
        # Z rotation
        lx_, ly_ = lx_ * cz_ - ly_ * sz_, lx_ * sz_ + ly_ * cz_
        new_v.append((px + lx_ + dx, py + ly_ + dy))
        new_z.append(lz_)
    frag.vertices = new_v
    frag.z_map = new_z
    frag.z_offset += dz


def rigid_transform_group(frags, a, ox, oy, oz, rot, scl, rx=0.0, ry=0.0):
    """The same transform on ALL fragments of the group, about ONE
    shared pivot — the group moves as a rigid body."""
    if not frags:
        return
    if len(frags) == 1:
        rigid_transform(frags[0], a, ox, oy, oz, rot, scl, rx=rx, ry=ry)
        return
    pivot = group_pivot(frags)
    for frag in frags:
        rigid_transform(frag, a, ox, oy, oz, rot, scl, rx=rx, ry=ry,
                        pivot=pivot)


def build_mesh(fragments, depth=0.0):
    """Fragments → (vertices3d, faces, face_materials, face_fragment).

    depth == 0 : flat caps (front face, normal +Z)
    depth  > 0 : solid — front cap, back cap (mirrored winding),
                 quad walls along the contours.
    faces: lists of 3 (tri) or 4 (quad) indices, CCW = normal pointing outwards.
    """
    vertices = []
    faces = []
    face_mat = []
    face_frag = []

    for fi, frag in enumerate(fragments):
        mat = frag.placed.material
        n = len(frag.vertices)
        if depth <= 0.0:
            base = len(vertices)
            zo = frag.z_offset
            zm = frag.z_map
            fv = frag.vertices
            if zm is None:
                vertices.extend([(x, y, zo) for (x, y) in fv])
            else:
                vertices.extend([(fv[i][0], fv[i][1], zo + zm[i])
                                 for i in range(len(fv))])
            for f in frag.triangles:
                faces.append(tuple(base + i for i in f))
                face_mat.append(mat)
                face_frag.append(fi)
            continue

        zf = depth / 2.0 + frag.z_offset
        zb = -depth / 2.0 + frag.z_offset
        zm = frag.z_map
        fv = frag.vertices
        base_f = len(vertices)
        # profiler optimisation: list comprehensions instead of generators
        # (1.1M generator steps per 5 evals), triangle tuples directly.
        if zm is None:
            vertices.extend([(x, y, zf) for (x, y) in fv])
            base_b = len(vertices)
            vertices.extend([(x, y, zb) for (x, y) in fv])
        else:
            vertices.extend([(fv[i][0], fv[i][1], zf + zm[i])
                             for i in range(len(fv))])
            base_b = len(vertices)
            vertices.extend([(fv[i][0], fv[i][1], zb + zm[i])
                             for i in range(len(fv))])

        tris = frag.triangles
        # Faces are MIXED tris/quads in grid mode — indexing t[0..2] used
        # to silently drop the 4th corner of every quad, which punched a
        # hole into each one (front and back) and left the solid open.
        # Branching on the two common sizes avoids a generator frame per
        # face (111k of them per evaluation on a line of text).
        for f in tris:
            n = len(f)
            if n == 4:
                a, b, c, d = f
                faces.append((base_f + a, base_f + b, base_f + c, base_f + d))
                faces.append((base_b + d, base_b + c, base_b + b, base_b + a))
            elif n == 3:
                a, b, c = f
                faces.append((base_f + a, base_f + b, base_f + c))
                faces.append((base_b + c, base_b + b, base_b + a))
            else:
                faces.append(tuple([base_f + i for i in f]))
                faces.append(tuple([base_b + i for i in reversed(f)]))
        face_mat.extend([mat] * (2 * len(tris)))
        face_frag.extend([fi] * (2 * len(tris)))
        # Walls sit on the REAL cap border (every edge used by exactly one
        # face), not on the assumed contour loops. Earcut drops collinear
        # points, so loops and cap border can disagree — walls built from
        # the loops then float free and the solid tears open.
        for (i0, i1) in frag.border:          # cached, see Fragment.border
            faces.append((base_f + i0, base_b + i0,
                          base_b + i1, base_f + i1))
            face_mat.append(mat)
            face_frag.append(fi)

    return vertices, faces, face_mat, face_frag


# ---------------------------------------------------------------------------
# OBJ output (V0 test format; replaced in the kit by Modo mesh writing)
# ---------------------------------------------------------------------------

_MTL_COLORS = [(0.85, 0.85, 0.85), (0.90, 0.45, 0.15), (0.25, 0.60, 0.90),
               (0.40, 0.80, 0.40), (0.85, 0.30, 0.55), (0.95, 0.80, 0.25)]


def write_obj(path, vertices, faces, face_mat, face_frag, fragments):
    materials = []
    for m in face_mat:
        if m not in materials:
            materials.append(m)

    mtl_path = path.rsplit('.', 1)[0] + '.mtl'
    with open(mtl_path, 'w') as f:
        for i, m in enumerate(materials):
            r, g, b = _MTL_COLORS[i % len(_MTL_COLORS)]
            f.write('newmtl %s\nKd %.3f %.3f %.3f\n\n' % (m, r, g, b))

    with open(path, 'w') as f:
        f.write('# TypeOp V0 engine test\n')
        f.write('mtllib %s\n' % mtl_path.split('/')[-1])
        for (x, y, z) in vertices:
            f.write('v %.6f %.6f %.6f\n' % (x, y, z))

        current_frag = None
        current_mat = None
        for face, mat, fi in zip(faces, face_mat, face_frag):
            if fi != current_frag:
                current_frag = fi
                p = fragments[fi].placed
                safe = p.char if p.char.isalnum() else 'x%04X' % ord(p.char)
                f.write('o char_%03d_%s\n' % (p.char_index, safe))
            if mat != current_mat:
                current_mat = mat
                f.write('usemtl %s\n' % mat)
            f.write('f %s\n' % ' '.join(str(i + 1) for i in face))
