# -*- coding: utf-8 -*-
"""Engine tests for the block transform (TypeOp 0.38.0).

    WARNING — THIS FILE DOES NOT BELONG IN lxserv/.
    At startup Modo imports EVERY .py in lxserv/. A test file with
    sys.exit() silently aborts the server import there: no error
    message, half the kit is simply missing. Tests live under tests/ and
    run in plain CPython, without Modo.

Run:  python3 tests/test_engine.py
Exit:  0 = all green, 1 = at least one case red.
"""

import json
import math
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KIT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_KIT, 'libs'))

FONTS = os.path.join(_KIT, 'fonts')
REG = os.path.join(FONTS, 'DejaVuSans.ttf')
BOLD = os.path.join(FONTS, 'DejaVuSans-Bold.ttf')
FIXTURE = os.path.join(_HERE, 'fixtures', 'typeop_transform_fixture.json')

from typeop_engine.document import (load_json, parse_markdown,   # noqa: E402
                                    parse_transform, Paragraph,
                                    override_rotation, ROT_OFF, ROT_FIXED,
                                    ROT_OFFSET, ROT_UPRIGHT)
from typeop_engine.layout import layout_document, block_transform  # noqa: E402
from typeop_engine.tessellate import (tessellate_glyph, build_mesh,  # noqa: E402
                                      apply_block_transforms,
                                      rotate_block_offsets,
                                      rigid_transform, rigid_transform_group,
                                      group_fragments, group_indices,
                                      group_pivot)

RESULTS = []
EPS = 1e-9


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def check(name, ok, detail=''):
    RESULTS.append((name, bool(ok), detail))
    print('%s  %s%s' % ('PASS' if ok else 'FAIL', name,
                        ('  -- %s' % detail) if detail and not ok else ''))
    return bool(ok)


def close(a, b, eps=1e-6):
    return abs(a - b) <= eps


def vclose(a, b, eps=1e-6):
    return len(a) == len(b) and all(close(x, y, eps) for x, y in zip(a, b))


# scl as a TUPLE: 1.0 = neutral. As a SCALAR 1.0 would be a delta and
# thus double size — the trap that turned the first test run
# red.
NEUTRAL = (1.0, 1.0, 1.0)

IDENT = [1.0, 0.0, 0.0, 0.0,
         0.0, 1.0, 0.0, 0.0,
         0.0, 0.0, 1.0, 0.0,
         0.0, 0.0, 0.0, 1.0]


def translation(tx, ty, tz):
    m = list(IDENT)
    m[3], m[7], m[11] = tx, ty, tz
    return m


def rot_y(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [c, 0.0, s, 0.0,
            0.0, 1.0, 0.0, 0.0,
            -s, 0.0, c, 0.0,
            0.0, 0.0, 0.0, 1.0]


def doc_json(blocks, frame=None, base_size=1.0):
    """Builds a document and sets missing fonts to the kit regular."""
    data = {'version': 1, 'blocks': blocks}
    if frame:
        data['frame'] = frame
    doc = load_json(json.dumps(data), base_size=base_size, base_font=REG)
    for para in doc.paragraphs:
        for run in para.runs:
            if not run.font:
                run.font = REG
    if frame and frame.get('width'):
        doc.frame_width = float(frame['width'])
    return doc


def para_block(text, align='left', transform=None, **kw):
    b = {'type': 'paragraph', 'align': align, 'runs': [{'text': text}]}
    if transform is not None:
        b['transform'] = transform
    b.update(kw)
    return b


def by_line(placed):
    lines = {}
    for p in placed:
        lines.setdefault(p.line_index, []).append(p)
    for ps in lines.values():
        ps.sort(key=lambda q: q.char_index)
    return lines


def line_span(glyphs):
    """(x_start, x_end) of a line from the pen positions — x_end is the
    pen position of the last glyph plus its advance."""
    first, last = glyphs[0], glyphs[-1]
    end = last.x + last.font.advance(last.glyph) * last.scale
    return first.x, end


def local_anchor(glyphs, align):
    """The local anchor point of a label from real typesetting: X by align,
    Y = baseline of the FIRST line, Z = 0."""
    x0, x1 = line_span(glyphs)
    if align == 'center':
        ax = (x0 + x1) / 2.0
    elif align == 'right':
        ax = x1
    else:
        ax = x0
    return (ax, glyphs[0].y, 0.0)


def transform_point(matrix, point):
    """One point through EXACTLY the code the meshop uses as well —
    via a one-vertex fragment. That way the test checks the convention
    as shipped, not a second computation inside the test."""
    class _P(object):
        pass
    p = _P()
    p.para = Paragraph(transform=matrix)

    class _F(object):
        pass
    f = _F()
    f.placed = p
    f.vertices = [(0.0, 0.0)]
    verts = [tuple(point)]
    apply_block_transforms([f], verts, copies=1)
    return verts[0]


# ---------------------------------------------------------------------------
# 1) Backward compatibility, byte-exact
# ---------------------------------------------------------------------------

# These numbers come from the UNCHANGED 0.37.2 engine (before the
# transform rework). A document without "transform" must reproduce
# them exactly — position, baseline and all three indices.
GOLDEN = {
    'json_mixed': [
        ('H', 0.000000000, 0.000000000, 0, 0, 0),
        ('a', 1.031480241, 0.000000000, 1, 0, 0),
        ('l', 1.872069658, 0.000000000, 2, 0, 0),
        ('l', 2.253181514, 0.000000000, 3, 0, 0),
        ('o', 2.634293369, 0.000000000, 4, 0, 0),
        ('W', 3.909578031, 0.000000000, 5, 1, 0),
        ('e', 5.185532485, 0.000000000, 6, 1, 0),
        ('l', 6.029470864, 0.000000000, 7, 1, 0),
        ('t', 6.410582719, 0.000000000, 8, 1, 0),
        ('2', 0.000000000, -3.000000000, 9, 2, 1),
        ('5', 0.872739451, -3.000000000, 10, 2, 1),
        ('0', 1.745478902, -3.000000000, 11, 2, 1),
        ('l', 3.054253182, -3.000000000, 12, 3, 1),
        ('x', 3.435365037, -3.000000000, 13, 3, 1),
        ('h', 4.901205626, -3.000000000, 14, 4, 1),
        ('e', 6.205291360, -3.000000000, 15, 4, 1),
        ('l', 7.471198928, -3.000000000, 16, 4, 1),
        ('l', 8.042866711, -3.000000000, 17, 4, 1),
        ('E', 0.000000000, -5.500000000, 18, 5, 2),
        ('n', 0.866711319, -5.500000000, 19, 5, 2),
        ('d', 1.736101808, -5.500000000, 20, 5, 2),
        ('e', 2.606831882, -5.500000000, 21, 5, 2),
    ],
    'json_wrapped': [
        ('D', 0.000000000, 0.000000000, 0, 0, 0),
        ('e', 1.056262559, 0.000000000, 1, 0, 0),
        ('r', 1.900200938, 0.000000000, 2, 0, 0),
        ('s', 0.000000000, -1.600000000, 3, 1, 1),
        ('c', 0.714668453, -1.600000000, 4, 1, 1),
        ('h', 1.468854655, -1.600000000, 5, 1, 1),
        ('n', 2.338245144, -1.600000000, 6, 1, 1),
        ('e', 3.207635633, -1.600000000, 7, 1, 1),
        ('l', 4.051574012, -1.600000000, 8, 1, 1),
        ('l', 4.432685867, -1.600000000, 9, 1, 1),
        ('e', 4.813797723, -1.600000000, 10, 1, 1),
        ('b', 0.000000000, -3.200000000, 11, 2, 2),
        ('r', 0.870730074, -3.200000000, 12, 2, 2),
        ('a', 1.434695244, -3.200000000, 13, 2, 2),
        ('u', 2.275284662, -3.200000000, 14, 2, 2),
        ('n', 3.144675151, -3.200000000, 15, 2, 2),
        ('e', 4.014065640, -3.200000000, 16, 2, 2),
        ('F', 0.000000000, -4.800000000, 17, 3, 3),
        ('u', 0.713998660, -4.800000000, 18, 3, 3),
        ('c', 1.583389149, -4.800000000, 19, 3, 3),
        ('h', 2.337575352, -4.800000000, 20, 3, 3),
        ('s', 3.206965841, -4.800000000, 21, 3, 3),
        ('s', 0.000000000, -6.400000000, 22, 4, 4),
        ('p', 0.714668453, -6.400000000, 23, 4, 4),
        ('r', 1.585398526, -6.400000000, 24, 4, 4),
        ('i', 2.149363697, -6.400000000, 25, 4, 4),
        ('n', 2.530475553, -6.400000000, 26, 4, 4),
        ('g', 3.399866042, -6.400000000, 27, 4, 4),
        ('t', 4.270596115, -6.400000000, 28, 4, 4),
        ('u', 0.000000000, -8.000000000, 29, 5, 5),
        ('e', 0.869390489, -8.000000000, 30, 5, 5),
        ('b', 1.713328868, -8.000000000, 31, 5, 5),
        ('e', 2.584058942, -8.000000000, 32, 5, 5),
        ('r', 3.427997321, -8.000000000, 33, 5, 5),
        ('d', 0.000000000, -9.600000000, 34, 6, 6),
        ('e', 0.870730074, -9.600000000, 35, 6, 6),
        ('n', 1.714668453, -9.600000000, 36, 6, 6),
        ('f', 0.000000000, -11.200000000, 37, 7, 7),
        ('a', 0.482920295, -11.200000000, 38, 7, 7),
        ('u', 1.323509712, -11.200000000, 39, 7, 7),
        ('l', 2.192900201, -11.200000000, 40, 7, 7),
        ('e', 2.574012056, -11.200000000, 41, 7, 7),
        ('n', 3.417950435, -11.200000000, 42, 7, 7),
        ('H', 0.000000000, -12.800000000, 43, 8, 8),
        ('u', 1.031480241, -12.800000000, 44, 8, 8),
        ('n', 1.900870730, -12.800000000, 45, 8, 8),
        ('d', 2.770261219, -12.800000000, 46, 8, 8),
    ],
    'markdown': [
        ('T', 0.000000000, 0.000000000, 0, 0, 0),
        ('i', 1.871399866, 0.000000000, 1, 0, 0),
        ('t', 2.811788346, 0.000000000, 2, 0, 0),
        ('e', 4.123241795, 0.000000000, 3, 0, 0),
        ('l', 5.983924983, 0.000000000, 4, 0, 0),
        ('R', 0.000000000, -3.200000000, 5, 1, 1),
        ('i', 0.953114534, -3.200000000, 6, 1, 1),
        ('c', 1.334226390, -3.200000000, 7, 1, 1),
        ('h', 2.088412592, -3.200000000, 8, 1, 1),
        ('t', 3.393837910, -3.200000000, 9, 2, 1),
        ('e', 4.049564635, -3.200000000, 10, 2, 1),
        ('x', 4.979906229, -3.200000000, 11, 2, 1),
        ('t', 5.864701942, -3.200000000, 12, 2, 1),
        ('i', 6.956463496, -3.200000000, 13, 3, 1),
        ('n', 7.337575352, -3.200000000, 14, 3, 1),
        ('M', 8.643000670, -3.200000000, 15, 4, 1),
        ('o', 9.826523778, -3.200000000, 16, 4, 1),
        ('d', 10.665773610, -3.200000000, 17, 4, 1),
        ('o', 11.536503684, -3.200000000, 18, 4, 1),
        ('.', 12.375753516, -3.200000000, 19, 4, 1),
    ],
}

GOLDEN_DOCS = {
    'json_mixed': json.dumps({
        'version': 1,
        'blocks': [
            {'type': 'paragraph', 'align': 'left',
             'runs': [{'text': 'Hallo Welt'}]},
            {'type': 'paragraph', 'align': 'center',
             'runs': [{'text': '250 lx'}, {'text': ' hell', 'sizeFactor': 1.5}]},
            {'type': 'paragraph', 'align': 'right', 'spaceAfter': 0.9,
             'runs': [{'text': 'Ende'}]},
        ]}),
    'json_wrapped': json.dumps({
        'version': 1,
        'frame': {'width': 6.0},
        'blocks': [
            {'type': 'paragraph', 'align': 'justify',
             'runs': [{'text': 'Der schnelle braune Fuchs springt '
                               'ueber den faulen Hund'}]},
        ]}),
    'markdown': '# Titel\n\nRich **text** in *Modo*.',
}


def build_golden(name):
    text = GOLDEN_DOCS[name]
    if text.lstrip().startswith('{'):
        doc = load_json(text, base_size=1.0, base_font=REG)
        for para in doc.paragraphs:
            for r in para.runs:
                if not r.font:
                    r.font = REG
    else:
        doc = parse_markdown(text, {'regular': REG, 'bold': BOLD,
                                    'italic': REG, 'bolditalic': BOLD},
                             base_size=1.0)
    if name == 'json_wrapped':
        doc.frame_width = 6.0
    return doc


def test_1_backwards_compatible():
    for name in sorted(GOLDEN):
        placed, _stats = layout_document(build_golden(name))
        want = GOLDEN[name]
        if len(placed) != len(want):
            check('1 backward compatible: %s' % name, False,
                  '%d glyphs instead of %d' % (len(placed), len(want)))
            continue
        bad = None
        for i, (p, w) in enumerate(zip(placed, want)):
            got = (p.char, p.x, p.y, p.char_index, p.word_index, p.line_index)
            if got[0] != w[0] or not close(got[1], w[1], 1e-9) \
                    or not close(got[2], w[2], 1e-9) or got[3:] != w[3:]:
                bad = 'glyph %d: %r instead of %r' % (i, got, w)
                break
        check('1 backward compatible: %s' % name, bad is None, bad or '')
        # Without transform no vertex may move either.
        frags = [tessellate_glyph(p, cap_mode=0) for p in placed[:3]]
        verts, _f, _m, _ff = build_mesh(frags, depth=0.0)
        before = list(verts)
        moved = apply_block_transforms(frags, verts, copies=1)
        check('1 no vertex moved without transform: %s' % name,
              moved == 0 and verts == before,
              'moved=%d' % moved)


# ---------------------------------------------------------------------------
# 2) identity == local layout at the origin (left/center/right)
# ---------------------------------------------------------------------------

def test_2_identity_anchors():
    for align, expect in (('left', 'start'), ('center', 'mid'),
                          ('right', 'end')):
        doc = doc_json([para_block('250 lx', align, IDENT)])
        placed, _ = layout_document(doc)
        x0, x1 = line_span(placed)
        ax, ay, _az = local_anchor(placed, align)
        ok = close(ay, 0.0) and close(ax, 0.0)
        detail = 'align=%s span=(%.6f, %.6f) anchor_x=%.9f' % (
            align, x0, x1, ax)
        check('2 identity: anchor %s lies at the origin (%s)'
              % (expect, align), ok, detail)
        # and the matrix itself moves nothing
        pt = transform_point(IDENT, (0.5, -0.25, 3.0))
        check('2 identity matrix leaves points in place (%s)' % align,
              vclose(pt, (0.5, -0.25, 3.0)), str(pt))


# ---------------------------------------------------------------------------
# 3) pure translation: anchor lands exactly on (tx, ty, tz)
# ---------------------------------------------------------------------------

def test_3_translation():
    m = translation(2.5, 0.75, -1.25)
    doc = doc_json([para_block('250 lx', 'center', m)])
    placed, _ = layout_document(doc)
    anchor = local_anchor(placed, 'center')
    check('3 local anchor for centered is the origin',
          vclose(anchor, (0.0, 0.0, 0.0)), str(anchor))
    world = transform_point(m, anchor)
    check('3 translation: anchor lands on (2.5, 0.75, -1.25)',
          vclose(world, (2.5, 0.75, -1.25)), str(world))
    # whole fragment: every vertex moved by the same vector.
    frags = [tessellate_glyph(p, cap_mode=0) for p in placed]
    verts, _f, _m, _ff = build_mesh(frags, depth=0.0)
    before = list(verts)
    apply_block_transforms(frags, verts, copies=1)
    deltas = [(b[0] - a[0], b[1] - a[1], b[2] - a[2])
              for a, b in zip(before, verts)]
    check('3 translation moves every vertex equally',
          all(vclose(d, (2.5, 0.75, -1.25)) for d in deltas),
          str(deltas[:2]))


# ---------------------------------------------------------------------------
# 4) 90 degrees about Y: baseline direction rotates along, length stays
# ---------------------------------------------------------------------------

def test_4_rotation_y():
    m = rot_y(90.0)
    doc = doc_json([para_block('250 lx', 'left', m)])
    placed, _ = layout_document(doc)
    first, last = placed[0], placed[-1]
    local = (last.x - first.x, last.y - first.y, 0.0)
    a = transform_point(m, (first.x, first.y, 0.0))
    b = transform_point(m, (last.x, last.y, 0.0))
    world = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    len_local = math.sqrt(sum(c * c for c in local))
    len_world = math.sqrt(sum(c * c for c in world))
    check('4 rotation: baseline length stays',
          close(len_local, len_world), '%.9f vs %.9f' % (len_local, len_world))
    # +X (local) must point to -Z: p' = M*p, first COLUMN of the 3x3.
    check('4 rotation: baseline direction turns to -Z',
          close(world[0], 0.0) and close(world[2], -len_local),
          str(world))
    # The classic mistake would be M transposed: then it would point to +Z.
    check('4 rotation: not applied transposed',
          world[2] < 0.0, str(world))


# ---------------------------------------------------------------------------
# 5) mixed document: the flow pointer skips labels
# ---------------------------------------------------------------------------

def test_5_mixed_flow():
    both = doc_json([para_block('Eins', 'left'),
                     para_block('250 lx', 'center', translation(9.0, 9.0, 9.0)),
                     para_block('Drei', 'left')])
    without = doc_json([para_block('Eins', 'left'),
                        para_block('Drei', 'left')])
    p_both, _ = layout_document(both)
    p_wo, _ = layout_document(without)

    y_both = {}
    for p in p_both:
        y_both.setdefault(p.para.runs[0].text, p.y)
    y_wo = {}
    for p in p_wo:
        y_wo.setdefault(p.para.runs[0].text, p.y)
    d_both = y_both['Eins'] - y_both['Drei']
    d_wo = y_wo['Eins'] - y_wo['Drei']
    check('5 flow pointer: distance 1<->3 as without paragraph 2',
          close(d_both, d_wo), '%.9f vs %.9f' % (d_both, d_wo))
    check('5 label sits locally on the baseline y=0',
          close(y_both['250 lx'], 0.0), str(y_both['250 lx']))
    # paragraphs 1 and 3 sit exactly where they would without the label.
    same = all(close(a.x, b.x) and close(a.y, b.y)
               for a, b in zip([p for p in p_both
                                if p.para.runs[0].text != '250 lx'], p_wo))
    check('5 paragraphs in the flow unchanged', same)

    # frameHeight: a multi-line label must not enter the frame flow
    doc = doc_json([para_block('Fliesstext eins', 'left'),
                    para_block('Label\nzweite', 'left', IDENT)])
    doc.frame_height = 1.0
    doc.frame_advance = (100.0, 0.0)
    placed, _ = layout_document(doc)
    lbl = [p for p in placed if block_transform(p) is not None]
    check('5 frameHeight does not re-sort labels',
          all(p.x < 50.0 for p in lbl),
          str([round(p.x, 3) for p in lbl]))


# ---------------------------------------------------------------------------
# 6) broken matrix: field ignored, no raise
# ---------------------------------------------------------------------------

def test_6_broken():
    cases = [
        ('15 values', IDENT[:15]),
        ('17 values', IDENT + [1.0]),
        ('Strings', ['1.0'] * 16),
        ('mixed', IDENT[:15] + ['x']),
        ('not an array', 'nope'),
        ('object', {'m': IDENT}),
        ('Booleans', [True] * 16),
        ('NaN', IDENT[:15] + [float('nan')]),
        ('Inf', IDENT[:15] + [float('inf')]),
    ]
    for label, raw in cases:
        warnings = []
        try:
            got = parse_transform(raw, 7, warnings)
        except Exception as exc:            # noqa: BLE001
            check('6 broken (%s): no raise' % label, False, repr(exc))
            continue
        check('6 broken (%s): discarded + exactly one warning with block index'
              % label,
              got is None and len(warnings) == 1 and 'Block 7' in warnings[0],
              str(warnings))
    # ... and the document still loads and sets the block in the flow.
    doc = doc_json([para_block('Eins', 'left'),
                    para_block('Zwei', 'left', IDENT[:15])])
    check('6 document keeps loading, block falls into the flow',
          doc.paragraphs[1].transform is None and len(doc.warnings) == 1,
          str(doc.warnings))
    placed, _ = layout_document(doc)
    check('6 geometry is still produced', len(placed) == 8,
          '%d Glyphen' % len(placed))
    # NaN must never get through to the vertices.
    frags = [tessellate_glyph(p, cap_mode=0) for p in placed]
    verts, _f, _m, _ff = build_mesh(frags, depth=0.0)
    check('6 no NaN/Inf in the geometry',
          all(all(c == c and abs(c) != float('inf') for c in v)
              for v in verts))


# ---------------------------------------------------------------------------
# 7) shared fixture against the expected anchor points
# ---------------------------------------------------------------------------

def test_7_fixture():
    if not os.path.exists(FIXTURE):
        check('7 fixture present', False, FIXTURE)
        return
    with open(FIXTURE, 'r', encoding='utf-8') as f:
        fx = json.load(f)
    tol = float(fx.get('tolerance', 1e-9))
    doc = load_json(json.dumps(fx['document']), base_size=1.0, base_font=REG)
    for para in doc.paragraphs:
        for run in para.runs:
            if not run.font:
                run.font = REG
    check('7 fixture: all three matrices read',
          len(doc.paragraphs) == 3
          and all(p.transform is not None for p in doc.paragraphs)
          and not doc.warnings,
          str(doc.warnings))

    placed, _ = layout_document(doc)
    lines = by_line(placed)
    for exp in fx['expected']:
        bi = exp['block']
        para = doc.paragraphs[bi]
        glyphs = lines[bi]                       # one block = one line
        anchor = local_anchor(glyphs, para.align)
        check('7 block %d (%s): local anchor at the origin'
              % (bi, exp['label']),
              vclose(anchor, (0.0, 0.0, 0.0), max(tol, 1e-9)), str(anchor))
        world = transform_point(para.transform, anchor)
        check('7 block %d (%s): anchor lands on %s'
              % (bi, exp['label'], exp['anchor']),
              vclose(world, exp['anchor'], max(tol, 1e-9)), str(world))
        for probe in exp['probes']:
            got = transform_point(para.transform, probe['local'])
            check('7 block %d: probe %s -> %s'
                  % (bi, probe['local'], probe['world']),
                  vclose(got, probe['world'], max(tol, 1e-9)), str(got))


# ---------------------------------------------------------------------------
# 8) multi-line label: anchor stays the baseline of the FIRST line
# ---------------------------------------------------------------------------

def test_8_multiline():
    m = translation(4.0, 2.0, 0.0)
    doc = doc_json([{'type': 'paragraph', 'align': 'center',
                     'transform': m, 'lineSpacing': 1.6,
                     'runs': [{'text': 'ABC'}]},
                    {'type': 'paragraph', 'align': 'center',
                     'transform': m, 'lineSpacing': 1.6,
                     'runs': [{'text': 'DE'}]}])
    # Two blocks with the same matrix do NOT stack — both start at 0.
    placed, _ = layout_document(doc)
    lines = by_line(placed)
    check('8 two labels with the same matrix both start at y=0',
          close(lines[0][0].y, 0.0) and close(lines[1][0].y, 0.0),
          '%s / %s' % (lines[0][0].y, lines[1][0].y))

    # real multi-line label: wrap in the frame, two lines, one block.
    doc2 = doc_json([para_block('250 lx gemessen', 'center', m)],
                    frame={'width': 5.0})
    placed2, _ = layout_document(doc2)
    lines2 = by_line(placed2)
    check('8 label wraps into two lines', len(lines2) >= 2,
          '%d Zeilen' % len(lines2))
    if len(lines2) >= 2:
        first = lines2[min(lines2)]
        anchor = local_anchor(first, 'center')
        check('8 anchor is the baseline of the FIRST line',
              close(anchor[1], 0.0), str(anchor))
        second_y = lines2[min(lines2) + 1][0].y
        check('8 second line lies below (local, not in the flow)',
              second_y < -0.1, str(second_y))
        world = transform_point(m, anchor)
        check('8 multi-line: anchor lands on (4, 2, 0)',
              vclose(world, (4.0, 2.0, 0.0)), str(world))


# ---------------------------------------------------------------------------
# 9) order: transform comes LAST (solid, front+back, offsets)
# ---------------------------------------------------------------------------

def test_9_pipeline_order():
    m = translation(3.0, 0.0, 0.0)
    doc = doc_json([para_block('AB', 'left'),
                    para_block('CD', 'left', m)])
    placed, _ = layout_document(doc)
    frags = [tessellate_glyph(p, cap_mode=0) for p in placed]
    depth = 0.4
    verts, _f, _m, _ff = build_mesh(frags, depth=depth)
    before = list(verts)
    moved = apply_block_transforms(frags, verts, copies=2)
    check('9 exactly the label fragments moved', moved == 2, str(moved))
    # Front and back of a letter must move TOGETHER; an
    # off-by-one in the span computation would tear the solid open.
    n0 = len(frags[0].vertices) * 2
    n1 = len(frags[1].vertices) * 2
    flow_n = n0 + n1
    check('9 paragraph in the flow untouched',
          verts[:flow_n] == before[:flow_n])
    tail = [(b[0] - a[0], b[1] - a[1], b[2] - a[2])
            for a, b in zip(before[flow_n:], verts[flow_n:])]
    check('9 label moved completely (front AND back)',
          len(tail) > 0 and all(vclose(d, (3.0, 0.0, 0.0)) for d in tail),
          str(tail[:2]))
    # depth is preserved: front Z minus back Z is unchanged.
    zs = sorted({round(v[2], 6) for v in verts[flow_n:]})
    check('9 depth is preserved (pure translation)',
          len(zs) == 2 and close(zs[1] - zs[0], depth), str(zs))


# ---------------------------------------------------------------------------
# 10) scatter offsets rotate along with the label
# ---------------------------------------------------------------------------

def test_10_offsets_rotate():
    m = rot_y(90.0)
    doc = doc_json([para_block('A', 'left', m)])
    placed, _ = layout_document(doc)
    frags = [tessellate_glyph(p, cap_mode=0) for p in placed]
    offsets = [(1.0, 0.0, 0.0)] * len(frags[0].vertices)
    moved = rotate_block_offsets(frags, offsets, copies=1)
    check('10 offsets of a label are rotated', moved == 1)
    check('10 +X offset points to -Z (like the geometry)',
          all(vclose(o, (0.0, 0.0, -1.0)) for o in offsets),
          str(offsets[:1]))
    # No translation part in the offsets — otherwise every point would be
    # moved twice.
    m2 = translation(5.0, 5.0, 5.0)
    doc2 = doc_json([para_block('A', 'left', m2)])
    placed2, _ = layout_document(doc2)
    frags2 = [tessellate_glyph(p, cap_mode=0) for p in placed2]
    off2 = [(1.0, 2.0, 3.0)] * len(frags2[0].vertices)
    rotate_block_offsets(frags2, off2, copies=1)
    check('10 translation does NOT act on offsets',
          all(vclose(o, (1.0, 2.0, 3.0)) for o in off2), str(off2[:1]))


# ---------------------------------------------------------------------------
# 11) pivot units: word/line/block rotate as a rigid body
# ---------------------------------------------------------------------------

def _frags(text, align='left', transform=None, frame=None):
    doc = doc_json([para_block(text, align, transform)], frame=frame)
    placed, _ = layout_document(doc)
    return [tessellate_glyph(p, cap_mode=0) for p in placed]


def _bbox(frags):
    xs = [x for f in frags for (x, _y) in f.vertices]
    ys = [y for f in frags for (_x, y) in f.vertices]
    return min(xs), min(ys), max(xs), max(ys)


def test_11_pivot_units():
    # a) unit character is BIT-IDENTICAL to the behaviour up to 0.38: every
    #    letter rotates about its own pivot.
    a_frags = _frags('Hallo Welt')
    b_frags = _frags('Hallo Welt')
    for f in a_frags:
        rigid_transform(f, 1.0, 0.0, 0.0, 0.0, math.radians(30.0), NEUTRAL)
    for _k, grp in group_fragments(b_frags, 0):
        rigid_transform_group(grp, 1.0, 0.0, 0.0, 0.0, math.radians(30.0), NEUTRAL)
    same = all(vclose(p, q, 1e-12)
               for fa, fb in zip(a_frags, b_frags)
               for p, q in zip(fa.vertices, fb.vertices))
    check('11 unit character bit-identical to the old path', same)

    # b) grouping counts correctly
    frags = _frags('Hallo Welt')
    for unit, want in ((0, 9), (1, 2), (2, 1), (3, 1), (4, 1)):
        n = len(group_fragments(frags, unit))
        check('11 unit %d yields %d group(s)' % (unit, want),
              n == want, '%d' % n)

    # c) word unit: the WORD rotates rigidly — distances within the
    #    word stay, the letters keep their order.
    frags = _frags('Hallo Welt')
    groups = group_fragments(frags, 1)
    before = [[v for v in f.vertices] for f in frags]
    piv = [group_pivot(g) for _k, g in groups]
    for _k, grp in groups:
        rigid_transform_group(grp, 1.0, 0.0, 0.0, 0.0, math.radians(90.0), NEUTRAL)
    # pair distances within the first word unchanged (rigid)
    w0 = groups[0][1]
    d_before = [math.dist(before[i][0], before[i + 1][0])
                for i in range(len(w0) - 1)]
    d_after = [math.dist(w0[i].vertices[0], w0[i + 1].vertices[0])
               for i in range(len(w0) - 1)]
    check('11 word rotates rigidly: letter distances stay',
          all(close(x, y, 1e-9) for x, y in zip(d_before, d_after)),
          '%s vs %s' % ([round(x, 4) for x in d_before[:3]],
                        [round(y, 4) for y in d_after[:3]]))
    # The shared pivot is fixed: the word bbox centre does not move.
    cx = (min(v[0] for f in w0 for v in f.vertices)
          + max(v[0] for f in w0 for v in f.vertices)) / 2.0
    check('11 word pivot stays in place',
          close(cx, piv[0][0], 1e-9), '%.9f vs %.9f' % (cx, piv[0][0]))

    # d) 90 degrees about Z: a horizontal line becomes a vertical one.
    frags = _frags('Hallo Welt')
    bw_before = _bbox(frags)
    for _k, grp in group_fragments(frags, 2):
        rigid_transform_group(grp, 1.0, 0.0, 0.0, 0.0, math.radians(90.0), NEUTRAL)
    bw_after = _bbox(frags)
    w0_, h0_ = bw_before[2] - bw_before[0], bw_before[3] - bw_before[1]
    w1_, h1_ = bw_after[2] - bw_after[0], bw_after[3] - bw_after[1]
    check('11 line by 90 degrees: width and height swap',
          close(w1_, h0_, 1e-9) and close(h1_, w0_, 1e-9),
          '%.4fx%.4f -> %.4fx%.4f' % (w0_, h0_, w1_, h1_))

    # e) character unit with the SAME rotation: the line stays wide,
    #    every letter just spins in place. Exactly the
    #    difference that matters.
    frags = _frags('Hallo Welt')
    for _k, grp in group_fragments(frags, 0):
        rigid_transform_group(grp, 1.0, 0.0, 0.0, 0.0, math.radians(90.0), NEUTRAL)
    bc = _bbox(frags)
    check('11 character unit leaves the line wide',
          (bc[2] - bc[0]) > 0.8 * w0_,
          'width %.4f instead of ~%.4f' % (bc[2] - bc[0], w0_))

    # f) multiple lines: every line rotates about ITS pivot, not about a
    #    shared one.
    frags = _frags('Hallo Welt gemessen hier', frame={'width': 4.0})
    groups = group_fragments(frags, 2)
    check('11 multi-line: more than one line group', len(groups) >= 2,
          '%d' % len(groups))
    pivots = [group_pivot(g) for _k, g in groups]
    check('11 every line has its own pivot',
          len({round(p[1], 6) for p in pivots}) == len(pivots),
          str([round(p[1], 4) for p in pivots]))

    # g) block unit over two paragraphs with a matrix: two groups,
    #    stable indices (no id(), otherwise the randomness flickers).
    doc = doc_json([para_block('AB', 'left', IDENT),
                    para_block('CD', 'left', translation(3.0, 0.0, 0.0))])
    placed, _ = layout_document(doc)
    fr = [tessellate_glyph(p, cap_mode=0) for p in placed]
    keys1 = group_indices(fr, 3)
    placed2, _ = layout_document(doc_json(
        [para_block('AB', 'left', IDENT),
         para_block('CD', 'left', translation(3.0, 0.0, 0.0))]))
    fr2 = [tessellate_glyph(p, cap_mode=0) for p in placed2]
    keys2 = group_indices(fr2, 3)
    check('11 block index is stable across evaluations',
          keys1 == keys2 == [0, 0, 1, 1], '%s vs %s' % (keys1, keys2))

    # h) plain moving of a group: all members by the same
    #    vector, independent of the pivot.
    frags = _frags('Hallo')
    before = [[v for v in f.vertices] for f in frags]
    for _k, grp in group_fragments(frags, 2):
        rigid_transform_group(grp, 1.0, 0.5, -0.25, 0.0, 0.0, NEUTRAL)
    deltas = [(v[0] - b[0], v[1] - b[1])
              for f, bf in zip(frags, before)
              for v, b in zip(f.vertices, bf)]
    check('11 group offset moves all members equally',
          all(close(dx, 0.5, 1e-9) and close(dy, -0.25, 1e-9)
              for dx, dy in deltas))


# ---------------------------------------------------------------------------
# 12) rotation override: override the orientation, NEVER the position
# ---------------------------------------------------------------------------

def _roll_z(deg, tx=2.5, ty=0.75, tz=-1.25):
    """Source matrix: roll about Z (text tilted) plus position."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [c, -s, 0.0, tx,
            s, c, 0.0, ty,
            0.0, 0.0, 1.0, tz,
            0.0, 0.0, 0.0, 1.0]


def _axes(m):
    """The three column vectors = images of the local X/Y/Z axes."""
    return ([m[0], m[4], m[8]], [m[1], m[5], m[9]], [m[2], m[6], m[10]])


def _norm(v):
    return math.sqrt(sum(c * c for c in v))


def test_12_rotation_override():
    src = _roll_z(30.0)

    # a) THE promise: the position stays verbatim in EVERY mode.
    for mode in (ROT_OFF, ROT_FIXED, ROT_OFFSET, ROT_UPRIGHT):
        for angles in ((0.0, 0.0, 0.0), (17.0, -43.0, 91.0)):
            got = override_rotation(src, mode, *angles)
            check('12 position untouched (mode %d, angles %s)'
                  % (mode, angles[0]),
                  vclose((got[3], got[7], got[11]),
                         (src[3], src[7], src[11]), 0.0),
                  '%s instead of %s' % ((got[3], got[7], got[11]),
                                   (src[3], src[7], src[11])))

    # b) off = unchanged
    check('12 off leaves the matrix alone',
          override_rotation(src, ROT_OFF, 45.0, 45.0, 45.0) == src)

    # c) fixed REPLACES the orientation
    got = override_rotation(src, ROT_FIXED, 0.0, 0.0, 0.0)
    check('12 fixed(0,0,0) makes the orientation the identity',
          vclose(_axes(got)[0], (1.0, 0.0, 0.0))
          and vclose(_axes(got)[1], (0.0, 1.0, 0.0)), str(_axes(got)[0]))
    got = override_rotation(src, ROT_FIXED, 0.0, 90.0, 0.0)
    check('12 fixed(0,90,0): local +X points to -Z',
          vclose(_axes(got)[0], (0.0, 0.0, -1.0)), str(_axes(got)[0]))

    # d) fixed keeps the scale of the source matrix — otherwise labels
    #    change size when switching.
    scaled = [v * 3.0 if i % 4 != 3 else v for i, v in enumerate(src)]
    got = override_rotation(scaled, ROT_FIXED, 0.0, 0.0, 0.0)
    lens = [_norm(a) for a in _axes(got)]
    check('12 fixed keeps the scale (3x stays 3x)',
          all(close(l, 3.0) for l in lens), str([round(l, 4) for l in lens]))

    # e) offset ADDS ON TOP: 30 degrees source + 60 degrees = 90 degrees
    got = override_rotation(src, ROT_OFFSET, 0.0, 0.0, 60.0)
    check('12 offset adds onto the source orientation',
          vclose(_axes(got)[0], (0.0, 1.0, 0.0)), str(_axes(got)[0]))
    # and with 0 degrees offset is a no-op
    got0 = override_rotation(src, ROT_OFFSET, 0.0, 0.0, 0.0)
    check('12 offset(0,0,0) changes nothing', vclose(got0, src))

    # f) upright removes the roll, leaves the facing direction
    got = override_rotation(src, ROT_UPRIGHT)
    check('12 upright unrolls the text (30 degree roll gone)',
          vclose(_axes(got)[0], (1.0, 0.0, 0.0))
          and vclose(_axes(got)[1], (0.0, 1.0, 0.0)), str(_axes(got)[0]))
    # facing direction stays: label rotated about Y AND rolled -> after upright
    # the normal points unchanged, the local Y is horizontal.
    cy_, sy_ = math.cos(math.radians(50)), math.sin(math.radians(50))
    cz_, sz_ = math.cos(math.radians(35)), math.sin(math.radians(35))
    ry_ = [[cy_, 0.0, sy_], [0.0, 1.0, 0.0], [-sy_, 0.0, cy_]]
    rz_ = [[cz_, -sz_, 0.0], [sz_, cz_, 0.0], [0.0, 0.0, 1.0]]
    lin = [[sum(ry_[i][k] * rz_[k][j] for k in range(3)) for j in range(3)]
           for i in range(3)]
    tilted = [lin[0][0], lin[0][1], lin[0][2], 1.0,
              lin[1][0], lin[1][1], lin[1][2], 2.0,
              lin[2][0], lin[2][1], lin[2][2], 3.0,
              0.0, 0.0, 0.0, 1.0]
    up = override_rotation(tilted, ROT_UPRIGHT)
    n_before, n_after = _axes(tilted)[2], _axes(up)[2]
    check('12 upright keeps the facing direction',
          vclose(n_before, n_after), '%s vs %s' % (n_before, n_after))
    check('12 upright: local +X is horizontal (no Y component)',
          close(_axes(up)[0][1], 0.0), str(_axes(up)[0]))
    check('12 upright: axes stay orthonormal',
          all(close(_norm(a), 1.0) for a in _axes(up)), str(_axes(up)))

    # g) label faces exactly up: there is no "horizontal" —
    #    the matrix stays as it is instead of exploding.
    straight_up = [1.0, 0.0, 0.0, 0.0,
                   0.0, 0.0, -1.0, 5.0,
                   0.0, 1.0, 0.0, 0.0,
                   0.0, 0.0, 0.0, 1.0]
    check('12 upright on a vertical label: matrix unchanged',
          override_rotation(straight_up, ROT_UPRIGHT) == straight_up)

    # h) None stays None — an override never INVENTS a matrix.
    check('12 block without a matrix gets none',
          override_rotation(None, ROT_FIXED, 45.0, 0.0, 0.0) is None)

    # i) end to end: document with two labels, fixed(0,0,0). The
    #    anchor points must lie exactly on the translations, the
    #    letters however must be unrolled.
    m0, m1 = _roll_z(40.0, 1.0, 0.5, 2.0), _roll_z(-25.0, -3.0, 0.5, 0.0)
    doc = doc_json([para_block('250 lx', 'center', m0),
                    para_block('100 lx', 'center', m1)])
    for para in doc.paragraphs:
        para.transform = override_rotation(para.transform, ROT_FIXED,
                                           0.0, 0.0, 0.0)
    placed, _ = layout_document(doc)
    lines = by_line(placed)
    for bi, want in ((0, (1.0, 0.5, 2.0)), (1, (-3.0, 0.5, 0.0))):
        anchor = local_anchor(lines[bi], 'center')
        world = transform_point(doc.paragraphs[bi].transform, anchor)
        check('12 end to end: label %d stays on %s' % (bi, want),
              vclose(world, want), str(world))
    frags = [tessellate_glyph(p, cap_mode=0) for p in placed]
    verts, _f, _m, _ff = build_mesh(frags, depth=0.0)
    apply_block_transforms(frags, verts, copies=1)
    # unrolled means: all letters of a label at ONE height.
    n0 = sum(len(f.vertices) for f in frags[:len(lines[0])])
    ys = [v[1] for v in verts[:n0]]
    check('12 end to end: label 0 is level',
          (max(ys) - min(ys)) < 1.1, 'height %.4f' % (max(ys) - min(ys)))


# ---------------------------------------------------------------------------
# 13) empty is a valid state (placeholder can be switched off)
# ---------------------------------------------------------------------------

def test_13_empty_is_valid():
    """Without a placeholder an empty text channel yields zero geometry.

    The switch itself lives in the meshop and needs Modo. What can be
    tested — and that is the question it hinges on — is that the pipeline
    runs cleanly with zero paragraphs instead of raising: an exception would
    trigger the _LAST_GOOD replay and the old text would stay put,
    exactly the opposite of what is wanted.
    """
    style = {'regular': REG, 'bold': BOLD, 'italic': REG, 'bolditalic': BOLD}
    cases = [
        ('empty string', lambda: parse_markdown('', style, base_size=1.0)),
        ('whitespace only',
         lambda: parse_markdown('   \n\n\t ', style, base_size=1.0)),
        ('JSON without blocks',
         lambda: load_json('{"version": 1, "blocks": []}',
                           base_size=1.0, base_font=REG)),
        ('block with empty run',
         lambda: doc_json([para_block('', 'left')])),
        ('empty label WITH matrix',
         lambda: doc_json([para_block('', 'center', translation(1.0, 2.0, 3.0))])),
    ]
    for name, make in cases:
        try:
            doc = make()
            placed, stats = layout_document(doc)
            frags = [tessellate_glyph(p, cap_mode=0) for p in placed]
            verts, faces, mats, ffrag = build_mesh(frags, depth=0.25)
            moved = apply_block_transforms(frags, verts, copies=2)
            groups = group_fragments(frags, 2)
        except Exception as exc:                 # noqa: BLE001
            check('13 %s runs without exception' % name, False, repr(exc))
            continue
        check('13 %s -> zero geometry, no raise' % name,
              placed == [] and verts == [] and faces == []
              and moved == 0 and groups == [],
              'glyphs=%d verts=%d faces=%d' % (len(placed), len(verts),
                                                len(faces)))

    # The new helpers must cope with empty input — they run in the
    # meshop BEFORE any content check.
    check('13 group_pivot([]) returns the origin',
          group_pivot([]) == (0.0, 0.0, 0.0), str(group_pivot([])))
    check('13 group_indices([], *) is empty',
          all(group_indices([], u) == [] for u in range(5)))
    check('13 rotate_block_offsets([], []) is a no-op',
          rotate_block_offsets([], []) == 0)
    check('13 override_rotation(None) stays None',
          override_rotation(None, ROT_UPRIGHT) is None)

    # cross-check: as soon as there is text again, geometry is produced
    # again — the empty state must not poison anything permanently.
    doc = doc_json([para_block('250 lx', 'center')])
    placed, _ = layout_document(doc)
    frags = [tessellate_glyph(p, cap_mode=0) for p in placed]
    verts, faces, _m, _f = build_mesh(frags, depth=0.25)
    check('13 geometry is produced again after the empty state',
          len(placed) == 5 and len(verts) > 0 and len(faces) > 0,
          'glyphs=%d verts=%d' % (len(placed), len(verts)))


# ---------------------------------------------------------------------------

def main():
    for fn in (test_1_backwards_compatible, test_2_identity_anchors,
               test_3_translation, test_4_rotation_y, test_5_mixed_flow,
               test_6_broken, test_7_fixture, test_8_multiline,
               test_9_pipeline_order, test_10_offsets_rotate,
               test_11_pivot_units, test_12_rotation_override,
               test_13_empty_is_valid):
        print('\n--- %s ---' % fn.__name__)
        try:
            fn()
        except Exception:                    # noqa: BLE001
            import traceback
            check(fn.__name__, False, traceback.format_exc())

    failed = [r for r in RESULTS if not r[1]]
    print('\n%s' % ('=' * 68))
    print('%d cases, %d green, %d red' % (len(RESULTS),
                                           len(RESULTS) - len(failed),
                                           len(failed)))
    for name, _ok, detail in failed:
        print('  RED: %s -- %s' % (name, detail))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
