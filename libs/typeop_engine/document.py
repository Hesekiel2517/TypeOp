# -*- coding: utf-8 -*-
"""document.py — data model (styled runs) + parsers (Markdown subset,
JSON). Pure Python, no dependencies: content, fonts, sizes, materials,
paragraphs.
"""

import json
import re


class Run(object):
    """A text span with uniform style."""
    __slots__ = ('text', 'font', 'size', 'tracking', 'baseline_shift', 'material')

    def __init__(self, text, font, size=1.0, tracking=0.0,
                 baseline_shift=0.0, material='Default'):
        self.text = text
        self.font = font                    # path to the font file
        self.size = float(size)             # cap height in scene units
        self.tracking = float(tracking)     # extra advance in fractions of an em
        self.baseline_shift = float(baseline_shift)
        self.material = material

    def __repr__(self):
        return 'Run(%r, size=%.2f, mat=%s)' % (self.text[:20], self.size, self.material)


class Paragraph(object):
    __slots__ = ('runs', 'align', 'line_spacing', 'space_after', 'transform')

    def __init__(self, runs=None, align='left', line_spacing=1.6,
                 space_after=0.6, transform=None):
        self.runs = runs if runs is not None else []
        self.align = align                  # 'left' | 'center' | 'right'
        self.line_spacing = float(line_spacing)  # baseline distance in multiples of the size
        self.space_after = float(space_after)    # extra space after the paragraph (× size)
        # 16 floats, row-major 4x4, transforms COLUMN vectors (p' = M*p);
        # translation in [3], [7], [11]. None = in the text flow as before.
        self.transform = transform


class Document(object):
    __slots__ = ('paragraphs', 'frame_width', 'defaults', 'hyphenate',
                 'ligatures', 'frame_height', 'frame_advance', 'warnings')

    def __init__(self, paragraphs=None, frame_width=0.0, defaults=None):
        # load warnings (e.g. a broken "transform" field). The engine does not
        # know Modo and must not log — the meshop flushes this list
        # once into the Event Log.
        self.warnings = []
        self.hyphenate = None               # None or a language code ('de_DE')
        self.ligatures = False              # apply GSUB 'liga'
        self.frame_height = 0.0             # 0 = single frame (no flow)
        self.frame_advance = (0.0, 0.0)     # offset frame i -> i+1
        self.paragraphs = paragraphs if paragraphs is not None else []
        self.frame_width = float(frame_width)   # 0 = no wrapping
        self.defaults = defaults or {}

    def char_count(self):
        return sum(len(r.text) for p in self.paragraphs for r in p.runs)


# ---------------------------------------------------------------------------
# Markdown subset parser
# ---------------------------------------------------------------------------

_HEADING_SIZES = {1: 2.0, 2: 1.5, 3: 1.25}

# token order matters: *** before ** before *
_TOKEN_RE = re.compile(r'(\*\*\*|\*\*|\*|\{mat:[^}]+\}|\{/mat\})')


def _parse_inline(text, style_map, base_size, default_material):
    """Splits a line into runs; style flags toggle at the markers.
    """
    runs = []
    bold = False
    italic = False
    material = default_material

    def style_font():
        if bold and italic:
            return style_map.get('bolditalic') or style_map.get('bold') \
                or style_map['regular']
        if bold:
            return style_map.get('bold') or style_map['regular']
        if italic:
            return style_map.get('italic') or style_map['regular']
        return style_map['regular']

    for part in _TOKEN_RE.split(text):
        if part == '':
            continue
        if part == '***':
            bold = not bold
            italic = not italic
        elif part == '**':
            bold = not bold
        elif part == '*':
            italic = not italic
        elif part.startswith('{mat:'):
            material = part[5:-1].strip() or default_material
        elif part == '{/mat}':
            material = default_material
        else:
            runs.append(Run(part, style_font(), size=base_size,
                            material=material))
    return runs


def parse_markdown(text, style_map, base_size=1.0, frame_width=0.0,
                   default_material='Default', line_spacing=1.6):
    """Markdown subset → Document.

    style_map: {'regular': path, 'bold': path, 'italic': path,
                'bolditalic': path} — 'regular' is required.
    base_size: cap height of body text in scene units.
    """
    if 'regular' not in style_map:
        raise ValueError("style_map needs at least the 'regular' entry")

    doc = Document(frame_width=frame_width,
                   defaults={'size': base_size, 'font': style_map['regular']})

    # split paragraphs at blank lines; single newlines become
    # spaces (classic Markdown behaviour).
    blocks = re.split(r'\n\s*\n', text.strip('\n'))
    for block in blocks:
        block = block.strip()
        if not block:
            continue

        m = re.match(r'^(#{1,3})\s+(.*)$', block, re.S)
        if m:
            level = len(m.group(1))
            content = ' '.join(m.group(2).split('\n'))
            size = base_size * _HEADING_SIZES[level]
            hmap = dict(style_map)
            # set headings in the bold face by default
            hmap['regular'] = style_map.get('bold') or style_map['regular']
            hmap['italic'] = style_map.get('bolditalic') or hmap['regular']
            runs = _parse_inline(content, hmap, size, default_material)
            doc.paragraphs.append(Paragraph(runs, line_spacing=line_spacing,
                                            space_after=0.8))
        else:
            content = ' '.join(block.split('\n'))
            runs = _parse_inline(content, style_map, base_size,
                                 default_material)
            doc.paragraphs.append(Paragraph(runs, line_spacing=line_spacing))
    return doc


# ---------------------------------------------------------------------------
# JSON loader (the editor's exchange format)
# ---------------------------------------------------------------------------

def parse_transform(raw, index=0, warnings=None):
    """Block "transform" -> list of 16 floats or None.

    Convention (shared with the IES/LMS Viz Kit, see
    tests/fixtures/typeop_transform_fixture.json): a 4x4 matrix stored
    row-major that transforms COLUMN VECTORS (p' = M*p), translation
    in elements [3], [7], [11]. The last row is not validated
    and is ignored when applied.

    A broken field is not fatal: it is discarded (the block
    behaves as if it had no transform) and a line is stored in
    `warnings`. "never empty geometry" still holds.
    """
    if raw is None:
        return None

    def bad(reason):
        if warnings is not None:
            warnings.append('Block %d: "transform" ignored (%s)'
                            % (index, reason))
        return None

    if isinstance(raw, (str, bytes, dict)) or not isinstance(raw, (list, tuple)):
        return bad('not an array')
    if len(raw) != 16:
        return bad('%d values instead of 16' % len(raw))
    out = []
    for k, val in enumerate(raw):
        # bool is an int in Python — still nonsense as a matrix value.
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return bad('element %d is not a float (%r)' % (k, val))
        f = float(val)
        # NaN/Inf would pull half the scene into nowhere; a
        # discarded field is by far the friendlier failure mode.
        if f != f or f in (float('inf'), float('-inf')):
            return bad('element %d is not finite (%r)' % (k, val))
        out.append(f)
    return out


def _euler_xyz(rx, ry, rz):
    """Degrees -> 3x3 rotation, order X, then Y, then Z.

    Same order as rigid_transform in the effector — two
    rotation conventions in one kit would be a trap.
    """
    import math
    cx, sx = math.cos(math.radians(rx)), math.sin(math.radians(rx))
    cy, sy = math.cos(math.radians(ry)), math.sin(math.radians(ry))
    cz, sz = math.cos(math.radians(rz)), math.sin(math.radians(rz))
    mx = [[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]]
    my = [[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]]
    mz = [[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]]
    return _mat3_mul(mz, _mat3_mul(my, mx))


def _mat3_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
            for i in range(3)]


def _linear_part(m):
    return [[m[0], m[1], m[2]], [m[4], m[5], m[6]], [m[8], m[9], m[10]]]


def _column_scales(lin):
    """Lengths of the column vectors = the scale contained in the
    linear part. Reapplied when the orientation is replaced,
    so that only the ROTATION changes, not the font size."""
    import math
    out = []
    for j in range(3):
        n = math.sqrt(sum(lin[i][j] ** 2 for i in range(3)))
        out.append(n if n > 1e-12 else 1.0)
    return out


def _compose(lin, m):
    """3x3 + translation of the original matrix -> new 16-float matrix.
    The translation is copied verbatim — no override touches
    a label's position."""
    return [lin[0][0], lin[0][1], lin[0][2], m[3],
            lin[1][0], lin[1][1], lin[1][2], m[7],
            lin[2][0], lin[2][1], lin[2][2], m[11],
            0.0, 0.0, 0.0, 1.0]


ROT_OFF = 0
ROT_FIXED = 1
ROT_OFFSET = 2
ROT_UPRIGHT = 3


def override_rotation(m, mode, rx=0.0, ry=0.0, rz=0.0):
    """Override a block's orientation, position untouched.

    mode:
      ROT_OFF     — matrix unchanged.
      ROT_FIXED   — orientation is REPLACED by the Euler angles.
                    The scale from the source matrix is kept,
                    so the label keeps its size.
      ROT_OFFSET  — the Euler rotation is ADDED ON TOP of the existing
                    orientation (in parent space, i.e.
                    "all labels 90 degrees further").
      ROT_UPRIGHT — the label's facing direction stays, only the roll
                    is removed: the text is level again. If a label
                    points exactly up or down there is no
                    "level" — then the matrix stays as it is.

    In EVERY mode m[3], m[7], m[11] stay verbatim. That is the
    promise the interplay with the IES kit rests on: the source
    decides WHERE a label sits, TypeOp may say HOW it is oriented.
    """
    if m is None or int(mode) == ROT_OFF:
        return m
    mode = int(mode)
    lin = _linear_part(m)
    scales = _column_scales(lin)

    if mode == ROT_OFFSET:
        return _compose(_mat3_mul(_euler_xyz(rx, ry, rz), lin), m)

    if mode == ROT_UPRIGHT:
        import math
        n = [lin[i][2] for i in range(3)]
        ln = math.sqrt(sum(c * c for c in n))
        if ln <= 1e-12:
            return m
        n = [c / ln for c in n]
        dot = n[1]                                  # (0,1,0) . n
        up = [-dot * n[0], 1.0 - dot * n[1], -dot * n[2]]
        lu = math.sqrt(sum(c * c for c in up))
        if lu <= 1e-9:
            return m               # label faces vertically: no reference
        up = [c / lu for c in up]
        right = [up[1] * n[2] - up[2] * n[1],
                 up[2] * n[0] - up[0] * n[2],
                 up[0] * n[1] - up[1] * n[0]]
        cols = (right, up, n)
        new = [[cols[j][i] * scales[j] for j in range(3)] for i in range(3)]
        return _compose(new, m)

    rot = _euler_xyz(rx, ry, rz)                    # ROT_FIXED
    new = [[rot[i][j] * scales[j] for j in range(3)] for i in range(3)]
    return _compose(new, m)


def load_json(data, base_size=None, base_font=None):
    """JSON string or dict -> Document.

    base_size/base_font: channel defaults injected by the meshop —
    runs with 'sizeFactor' scale relative to them (editor schema).
    """
    if isinstance(data, str):
        data = json.loads(data)
    if data.get('version') != 1:
        raise ValueError('Unknown document version: %r' % data.get('version'))

    d = dict(data.get('defaults', {}))
    if base_size is not None:
        d['size'] = base_size
    if base_font is not None and not d.get('font'):
        d['font'] = base_font
    frame = data.get('frame', {})
    doc = Document(frame_width=frame.get('width', 0.0), defaults=d)

    for bi, block in enumerate(data.get('blocks', [])):
        if block.get('type') != 'paragraph':
            continue
        p = Paragraph(align=block.get('align', frame.get('align', 'left')),
                      line_spacing=block.get('lineSpacing',
                                             frame.get('lineSpacing', 1.6)),
                      space_after=block.get('spaceAfter',
                                            frame.get('spaceAfter', 0.6)),
                      transform=parse_transform(block.get('transform'), bi,
                                                doc.warnings))
        for r in block.get('runs', []):
            base = d.get('size', 1.0)
            size = r.get('size')
            if size is None:
                size = base * float(r.get('sizeFactor', 1.0))
            p.runs.append(Run(
                text=r.get('text', ''),
                font=r.get('font', d.get('font')),
                size=size,
                tracking=r.get('tracking', 0.0),
                baseline_shift=r.get('baselineShift', 0.0),
                material=r.get('material', 'Default')))
        doc.paragraphs.append(p)
    return doc
