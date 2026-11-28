# python
# -*- coding: utf-8 -*-
"""TypeOp — rich text as a procedural mesh operation for Modo.

Formatted text (Markdown subset or TypeOp JSON) with multiple fonts,
sizes and materials per run, word wrap, alignment, selection sets and
weight maps per character/word/line. Pure Python engine in
libs/typeop_engine; this module hosts the Modo servers (package,
mesh operation, modifier item, schematic connections, commands).
"""

import os
import sys
import traceback

import lx
import lxifc
import lxu.command
import lxu.select

# ---------------------------------------------------------------------------
# Kit paths + engine import (passMonkey pattern: guards, errors to the Event Log)
# ---------------------------------------------------------------------------

_KIT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LIBS = os.path.join(_KIT_ROOT, 'libs')
_FONTS = os.path.join(_KIT_ROOT, 'fonts')
if _LIBS not in sys.path:
    sys.path.insert(0, _LIBS)

import logging
logging.getLogger('fontTools').setLevel(logging.ERROR)

_ENGINE_OK = False
_ENGINE_ERR = ''
try:
    from typeop_engine.document import (parse_markdown, load_json,
                                        override_rotation)
    from typeop_engine.layout import layout_document
    from typeop_engine.tessellate import (tessellate_glyph, build_mesh,
                                      tessellate_morph_fragment,
                                      apply_block_transforms,
                                      rotate_block_offsets,
                                      rigid_transform, rigid_transform_group,
                                      group_fragments)
    _ENGINE_OK = True
except Exception:
    _ENGINE_ERR = traceback.format_exc()
    try:
        lx.out('[TypeOp] engine import FAILED:\n%s' % _ENGINE_ERR)
    except Exception:
        pass


def _log(msg):
    try:
        lx.out('[TypeOp] %s' % msg)
    except Exception:
        pass


_LOGGED_ONCE = set()


def _log_once(msg):
    """Like _log, but each exact message only ONCE per Modo session.

    A meshop re-evaluates on every change and every frame; a
    broken matrix in the document would otherwise fill the Event Log
    with the same line several times per second. The price: whoever fixes the error
    and builds again later will not see the same message again —
    in return the log stays readable.
    """
    if msg in _LOGGED_ONCE:
        return
    _LOGGED_ONCE.add(msg)
    _log(msg)


SERVER = 'typeop.TypeOp'
USERNAME = 'TypeOp Rich Text'   # browser label; item type stays typeop.TypeOp

DEFAULT_FONTS = {
    'regular':    os.path.join(_FONTS, 'DejaVuSans.ttf'),
    'bold':       os.path.join(_FONTS, 'DejaVuSans-Bold.ttf'),
    'italic':     os.path.join(_FONTS, 'DejaVuSans-Oblique.ttf'),
    'bolditalic': os.path.join(_FONTS, 'DejaVuSans-BoldOblique.ttf'),
}

KIT_VERSION = '0.42.0'   # must match index.cfg; the gate checks it

DEFAULT_TEXT = '# TypeOp\n\nRich **text** in *Modo* \u2014 finally.'

# ---------------------------------------------------------------------------
# channels — the SINGLE source of truth (order = modifier indices).
# types: 's' string, 'i' integer/bool, 'f' float, 'd' distance.
# ---------------------------------------------------------------------------

CHANNELS = (
    # Text
    ('source',        'i', 0),      # 0 = text channel, 1 = file
    ('text',          's', None),
    ('filePath',      's', None),
    ('reload',        'i', 0),      # counter: forces re-eval in file mode
    # Fonts (empty = kit fallback DejaVu)
    ('fontRegular',   's', None),
    ('fontBold',      's', None),
    ('fontItalic',    's', None),
    ('fontBoldItalic', 's', None),
    # Layout
    ('size',          'd', 0.1),    # cap height in meters
    ('frameWidth',    'd', 0.0),    # 0 = no wrapping
    ('align',         'i', 0),      # 0 left / 1 centre / 2 right / 3 justify
    ('hyphenEnable',  'b', 0),      # hyphenation (pyphen)
    ('hyphenLang',    's', 'de_DE'),
    ('ligatures',     'b', 1),
    ('scaleReflow',   'b', 0),      # scaling reflows (metrics)      # GSUB-'liga' (fi, fl, ffi ...)
    ('frameHeight',   'd', 0.0),    # 0 = one frame; otherwise text flow
    ('frameAdvX',     'd', 0.0),    # offset frame i -> i+1
    ('frameAdvY',     'd', 0.0),
    ('lineSpacing',   'f', 1.6),
    ('tracking',      'f', 0.0),
    ('resolution',    'f', 1.0),    # quality factor (tolerance = 0.003 / res)
    # Output
    ('outputMode',    'i', 0),      # 0 flat / 1 solid / 2 curves / 3 points
    ('depth',         'd', 0.02),   # solid depth
    ('capMode',       'i', 0),      # 0 Tri / 1 Grid (quad) / 2 n-gon
    ('gridDensity',   'f', 24.0),   # cells per cap height (16 coarse - 32 fine)
    ('triDensity',    'f', 0.0),    # 0 = off; else split tris to cap/density
    ('curveType',     'i', 0),      # 0 polyline (keeps the shape) / 1 curve
    ('subdivide',     'i', 0),      # 0 polygons / 1 Catmull-Clark (quads only)
    ('smoothing',     'i', 8),
    ('rimSet',        'i', 1),      # wall faces -> 'TypeOp_Rim' pick set      # relaxation passes on the quad caps (0 = off)
    ('forceQuads',    'b', 0),
    ('rimLoops',      'i', 0),      # 0-3 contour-parallel quad rings      # Midpoint-Split -> 100% Quads
    ('writeMaps',     'b', 1),      # weight maps CharOrder/Word/Line/Random
    ('writeSets',     'b', 1),      # selection sets (PICK tags)
    # scatter morph bake
    ('writeScatter',  'b', 0),      # bake morph map "TypeOp_Scatter"
    ('scatterSeed',   'i', 1),
    ('scatterOffset', 'f', 2.0),    # offset in multiples of the size
    ('scatterRotate', 'f', 180.0),  # max. rotation about the fragment pivot (degrees)
    ('scatterScale',  'f', 0.5),    # scale scatter (+- factor)
    # built-in quick effector: activation per letter
    # from falloff or time drives rigid transforms about the pivot.
    ('fxMode',        'i', 0),      # 0 off / 1 falloff / 2 time (type-on)
    ('fxInvert',      'b', 0),      # invert activation (1-a)
    ('fxOffsetX',     'd', 0.0),
    ('fxOffsetY',     'd', 0.0),
    ('fxOffsetZ',     'd', 0.0),
    ('fxRotate',      'f', 0.0),    # degrees about the fragment pivot
    ('fxScaleX',      'p', 1.0),    # percent, 100% = neutral
    ('fxScaleY',      'p', 1.0),
    ('fxScaleZ',      'p', 1.0),
    ('fxTracking',    'd', 0.0),    # tracking delta x activation
    ('fxStart',       'f', 0.0),    # time mode: start time (seconds)
    ('fxDuration',    'f', 0.5),    # duration per letter
    ('fxStagger',     'f', 0.05),   # stagger per letter
    ('fxEase',        'b', 1),      # 0 linear / 1 smooth
    # variable fonts: wght/wdth as channels,
    # optionally modulated by activation PER LETTER (boldness wave).
    ('vfEnable',      'b', 0),
    ('vfWeight',      'f', 400.0),
    ('vfWidth',       'f', 100.0),
    ('vfFxWeight',    'f', 0.0),    # activation adds a * value to wght
    ('vfStep',        'f', 25.0),   # quantization (cache granularity)
    # text on curve (schematic input "Curve Input")
    ('curveOffset',   'd', 0.0),    # start offset along the curve
    ('curveIndex',    'i', 0),      # which curve of the mesh (0-based)
    ('curvePerLine',  'b', 0),      # line i -> curve curveIndex+i
    ('fxSpace',       'i', 1),      # effector space: 0 world / 1 curve
    ('fxRotateX',     'f', 0.0),    # 3D rotation (card flip)
    ('fxRotateY',     'f', 0.0),
    # glyph morphing: text A -> text B
    ('morphEnable',   'b', 0),
    ('morphText',     's', ''),     # target text (spaces are skipped)
    ('morphAmount',   'f', 0.0),    # global amount 0..1 (ANIMATABLE)
    ('morphUseFx',    'b', 0),      # 1: quick-effector activation drives per letter
    ('morphMethod',   'i', 0),      # 0 auto / 1 contour / 2 SDF
    ('morphRes',      'i', 72),     # SDF raster
    # pivot unit of the built-in effector. APPENDED AT THE END: the
    # order here defines the modifier indices, any insertion in
    # the middle would shift all following channels.
    ('fxPivot',       'i', 0),      # 0 character / 1 word / 2 line / 3 block / 4 all
    # block matrices from the document (IES labels): use them? and how
    # to orient them? None of these channels touches the POSITION.
    ('blockTransforms', 'b', 1),   # 0 = ignore matrices, text flows
    ('blockRotate',   'i', 0),     # 0 off / 1 fixed / 2 offset / 3 upright
    ('blockRotX',     'f', 0.0),
    ('blockRotY',     'f', 0.0),
    ('blockRotZ',     'f', 0.0),
    # placeholder for an empty text channel. ON is the first-contact comfort
    # (a new item shows something right away); OFF is linked operation, where
    # a placeholder would stand in the scene as ghost text as long as
    # the source has not delivered anything yet.
    ('placeholder',   'b', 1),
)

_TYPE_MAP = {
    'b': lx.symbol.sTYPE_BOOLEAN,
    'p': lx.symbol.sTYPE_PERCENT,
    's': lx.symbol.sTYPE_STRING,
    'i': lx.symbol.sTYPE_INTEGER,
    'f': lx.symbol.sTYPE_FLOAT,
    'd': lx.symbol.sTYPE_DISTANCE,
}

_ALIGN = {0: 'left', 1: 'center', 2: 'right', 3: 'justify'}

# error fallback ("never empty geometry"): the last valid
# pure Python payload per item ident. The stored
# payload replaces emptiness on errors.
_LAST_GOOD = {}


# ===========================================================================
# 1) PackageInstance + 2) Package
# ===========================================================================


# dropdown hints: int channels with text tokens — Modo renders them as
# automatic popups (readable tokens are stored instead of bare ints;
# scenes with plain int values stay compatible).
CHANNEL_HINTS = {
    'source':      ((0, 'text'), (1, 'file')),
    'align':       ((0, 'left'), (1, 'center'), (2, 'right'),
                    (3, 'justify')),
    'outputMode':  ((0, 'faces'), (1, 'solid'), (2, 'curves'),
                    (3, 'points')),
    'capMode':     ((0, 'triangles'), (1, 'quads'), (2, 'ngon')),
    'curveType':   ((0, 'polyline'), (1, 'curve')),
    'subdivide':   ((0, 'polygons'), (1, 'catmullClark')),
    'fxMode':      ((0, 'off'), (1, 'falloff'), (2, 'time')),
    'morphMethod': ((0, 'auto'), (1, 'contour'), (2, 'sdf')),
    'modScope':    ((0, 'characters'), (1, 'words'), (2, 'lines')),
    'modPivot':    ((0, 'character'), (1, 'word'), (2, 'line'),
                    (3, 'block'), (4, 'all')),
    'fxPivot':     ((0, 'character'), (1, 'word'), (2, 'line'),
                    (3, 'block'), (4, 'all')),
    'blockRotate': ((0, 'off'), (1, 'fixed'), (2, 'offset'),
                    (3, 'upright')),
    'fxSpace':     ((0, 'world'), (1, 'curve')),
    'modMode':     ((0, 'constant'), (1, 'time'),
                    (2, 'falloff')),
}

class TypeOpInstance(lxifc.PackageInstance):
    pass


class TypeOpPackage(lxifc.Package):

    def pkg_SetupChannels(self, add_chan):
        ac = lx.object.AddChannel(add_chan)
        for name, ctype, default in CHANNELS:
            ac.NewChannel(name, _TYPE_MAP[ctype])
            if ctype == 'p':
                ac.SetDefault(float(default), 0)
            elif ctype in ('i', 'b'):
                ac.SetDefault(0.0, int(default))
                if name in CHANNEL_HINTS:
                    ac.SetHint(CHANNEL_HINTS[name])
            elif ctype in ('f', 'd'):
                ac.SetDefault(float(default), 0)
            # strings: no numeric default; empty = runtime fallback

    def pkg_TestInterface(self, guid):
        return lx.service.GUID().Compare(
            guid, lx.symbol.u_PACKAGEINSTANCE) == 0

    def pkg_Attach(self):
        return TypeOpInstance()


# ===========================================================================
# 3) MeshOperation — the actual geometry
# ===========================================================================







def _mod_rand(m, char_index, comp):
    """Scatter multiplier for one effect component: 0% = 1.0 (no
    scatter), 100% = uniform in [-1, 1] including sign flips.
    Seed-stable per letter AND per component.
    """
    rz = float(m.get('modRandomize', 0.0))
    if rz <= 0.0:
        return 1.0
    import random
    r = random.Random(int(m.get('modSeed', 1)) * 100003
                      + char_index * 97 + comp * 7919).random() * 2.0 - 1.0
    return 1.0 + rz * (r - 1.0)


def _mod_selected(m, placed_glyph):
    """Selector: scope/range/random. Random is seed-stable per element
    index — no flicker across frames.
    """
    scope = int(m.get('modScope', 0))
    idx = (placed_glyph.char_index, placed_glyph.word_index,
           placed_glyph.line_index)[min(max(scope, 0), 2)]
    lo = int(m.get('modStart', 0))
    hi = int(m.get('modEnd', -1))
    if idx < lo or (hi >= 0 and idx > hi):
        return False
    frac = float(m.get('modRandom', 1.0))
    if frac < 1.0:
        import random
        r = random.Random(int(m.get('modSeed', 1)) * 100003 + idx).random()
        if r >= frac:
            return False
    return True


def _mod_activation(m, placed_glyph, pivot, t):
    """Activation of one modifier for one letter at the given pivot
    (constant / time / own falloff), including easing, invert and
    strength. Returns 0.0 for no effect.
    """
    mode = int(m.get('modMode', 0))
    if mode == 1:
        a = (t - float(m.get('modTStart', 0.0))
             - placed_glyph.char_index * float(m.get('modTStagger', 0.05))) \
            / max(float(m.get('modTDur', 0.5)), 1e-6)
        a = max(0.0, min(1.0, a))
    elif mode == 2:
        fall = m.get('_falloff')
        if fall is None:
            return 0.0
        try:
            a = max(0.0, min(1.0, fall.WeightF(pivot, 0, 0)))
        except Exception:
            return 0.0
    else:
        a = 1.0
    if int(m.get('modEase', 1)):
        a = a * a * (3.0 - 2.0 * a)
    if int(m.get('modInvert', 0)):
        a = 1.0 - a
    return a * float(m.get('modStrength', 1.0))


def _sets_for_faces(fragments, face_frag):
    """PICK tag per face; the tag string is built once per fragment.
    """
    tags = [
        'TypeChar_%04d;TypeWord_%03d;TypeLine_%03d' % (
            f.placed.char_index, f.placed.word_index, f.placed.line_index)
        for f in fragments]
    return [tags[i] for i in face_frag]


def _wall_flags(fragments, face_frag, face_mat):
    """True for wall faces (the extruded sides), False for caps.

    A wall is the strip between front and back: build_mesh appends those AFTER
    both caps of a fragment, so within each fragment the border quads are the
    trailing faces. We recover them the same way the geometry was built — by
    walking the fragment's face list — rather than guessing from normals, which
    would be one more unverified assumption.
    """
    # face_mat carries the material; caps and walls share it, so it cannot tell
    # them apart. Instead we count faces per fragment: the tessellator emits
    # cap faces first, then exactly len(border) wall quads. We mark the wall
    # faces by asking the fragment how many border edges it has.
    flags = []
    # group face indices by fragment, in order
    from collections import defaultdict
    per = defaultdict(list)
    for idx, fi in enumerate(face_frag):
        per[fi].append(idx)
    wall_idx = set()
    for fi, idxs in per.items():
        frag = fragments[fi]
        nborder = len(getattr(frag, 'border', ()) or ())
        # the trailing nborder faces of this fragment are the walls
        for j in idxs[len(idxs) - nborder:]:
            wall_idx.add(j)
    return [i in wall_idx for i in range(len(face_frag))]


# The rigid transform is pure vertex math and has lived in the engine
# since 0.39.0 — there it is testable without Modo. The alias keeps
# the old call sites and the name in the module.
_rigid_transform = rigid_transform


class TypeOpOperation(lxifc.MeshOperation):

    def __init__(self, values):
        self.v = values

    # -- build the document -----------------------------------------------------

    def _style_map(self):
        v = self.v
        sm = {}
        for slot, chan in (('regular', 'fontRegular'), ('bold', 'fontBold'),
                           ('italic', 'fontItalic'),
                           ('bolditalic', 'fontBoldItalic')):
            value = (v.get(chan) or '').strip()
            sm[slot] = self._resolve_font(value, chan) if value \
                else DEFAULT_FONTS[slot]
        return sm

    @staticmethod
    def _resolve_font(value, chan):
        """Path, 'path::N' (TTC) or font NAME ('Helvetica Bold') ->
        font reference. System fonts come from the font index."""
        base = value.rpartition('::')[0] if '::' in value else value
        if os.path.isfile(base if '::' in value else value):
            return value
        from typeop_engine import fontindex
        ref = fontindex.resolve(value, extra_dirs=(_FONTS,), log=_log)
        if ref:
            return ref
        hits = fontindex.suggest(value, extra_dirs=(_FONTS,), log=_log)
        _log('Font "%s" (%s) not found -> falling back to DejaVu.%s'
             % (value, chan,
                (' Did you mean: %s' % ', '.join(hits)) if hits else ''))
        slot = {'fontRegular': 'regular', 'fontBold': 'bold',
                'fontItalic': 'italic',
                'fontBoldItalic': 'bolditalic'}[chan]
        return DEFAULT_FONTS[slot]


    def _resolve_doc_fonts(self, doc):
        """JSON runs may carry font NAMES ("DejaVu Sans Bold") —
        resolved via the font index with a style fallback chain."""
        from typeop_engine import fontindex
        from typeop_engine.editor_doc import resolve_style_candidates
        cache = {}
        regular = self._style_map()['regular']
        for para in doc.paragraphs:
            for run in para.runs:
                ref = run.font
                if not ref:
                    run.font = regular
                    continue
                base = ref.rpartition('::')[0] if '::' in ref else ref
                if os.path.isfile(base if '::' in ref else ref):
                    continue                      # already a path/TTC ref
                if ref in cache:
                    run.font = cache[ref]
                    continue
                resolved = None
                for cand in resolve_style_candidates(ref):
                    resolved = fontindex.resolve(cand, extra_dirs=(_FONTS,),
                                                 log=_log)
                    if resolved:
                        break
                if not resolved:
                    _log('Run font "%s" not found -> regular slot' % ref)
                    resolved = regular
                cache[ref] = resolved
                run.font = resolved

    def _source_text(self):
        v = self.v
        if int(v['source']) == 1:
            path = (v.get('filePath') or '').strip()
            if not path:
                raise ValueError('File mode active but no path set')
            if path.lower().endswith('.docx'):
                from typeop_engine.docx_import import load_docx
                return load_docx(path)
            with open(path, 'r', encoding='utf-8') as f:
                return f.read()
        return v.get('text') or ''

    def _build_payload(self):
        """Engine pipeline -> pure Python payload (cacheable/replayable)."""
        v = self.v
        missing = [n for n, _t, _d in CHANNELS if n not in v]
        if missing:
            # Without this line a missing channel looks exactly like a
            # switch that does nothing: the .get() default silently wins.
            _log_once('TypeOp %s: no value for %s - the item predates these '
                      'channels. Recreate the item, or reload the scene '
                      'after a clean reinstall.'
                      % (KIT_VERSION, ', '.join(missing)))
        text = self._source_text()
        if not text.strip():
            # Empty means empty when the placeholder is off: zero
            # geometry is a valid state and triggers NO
            # error replay (_LAST_GOOD only kicks in on exceptions).
            text = DEFAULT_TEXT if int(v.get('placeholder', 1)) else ''

        if text.lstrip().startswith('{'):
            doc = load_json(text, base_size=float(v['size']),
                            base_font=self._style_map()['regular'])
            self._resolve_doc_fonts(doc)
        else:
            doc = parse_markdown(
                text, self._style_map(),
                base_size=float(v['size']),
                frame_width=float(v['frameWidth']),
                line_spacing=float(v['lineSpacing']))
        doc.frame_width = float(v['frameWidth'])
        if not text.lstrip().startswith('{'):
            # the alignment channel applies to Markdown/plain text; JSON
            # documents (editor) carry alignment per paragraph.
            for para in doc.paragraphs:
                para.align = _ALIGN.get(int(v['align']), 'left')
                # Up to 0.41 this loop sat one level too far left.
                # Two consequences: `tracking` only hit the LAST paragraph, and
                # with an empty document `para` was never bound — an
                # UnboundLocalError that surfaced via _LAST_GOOD as "the old
                # text stays put".
                for run in para.runs:
                    run.tracking += float(v['tracking'])

        doc.hyphenate = str(v.get('hyphenLang', 'de_DE')).strip() \
            if int(v.get('hyphenEnable', 0)) else None
        doc.ligatures = bool(int(v.get('ligatures', 1)))
        doc.frame_height = float(v.get('frameHeight', 0.0))
        doc.frame_advance = (float(v.get('frameAdvX', 0.0)),
                             float(v.get('frameAdvY', 0.0)))

        # The loader has already discarded broken "transform" fields; the
        # line with the block index belongs in the Event Log, not in an
        # abort.
        for warn in getattr(doc, 'warnings', ()):
            _log_once(warn)

        # Block matrices: first the master switch, then the orientation.
        # An override never INVENTS a matrix — paragraphs without transform
        # stay in the flow. And it never touches the position: the source
        # says WHERE a label sits, TypeOp may say HOW it is oriented.
        if not int(v.get('blockTransforms', 1)):
            for para in doc.paragraphs:
                para.transform = None
        else:
            rot_mode = int(v.get('blockRotate', 0))
            if rot_mode:
                rx = float(v.get('blockRotX', 0.0))
                ry = float(v.get('blockRotY', 0.0))
                rz = float(v.get('blockRotZ', 0.0))
                for para in doc.paragraphs:
                    if para.transform is not None:
                        para.transform = override_rotation(
                            para.transform, rot_mode, rx, ry, rz)

        # Text-on-curve XOR transform: both at once would be placement
        # against placement. The curve wins (it hangs on the graph, so it is
        # the more explicit statement); whoever wants both uses two items.
        if self.v.get('_curves') and any(
                getattr(p, 'transform', None) is not None
                for p in doc.paragraphs):
            _log_once('Curve input active - block transforms ignored')
            for para in doc.paragraphs:
                para.transform = None

        placed, _stats = layout_document(doc)
        activations = self._placed_activation(placed)
        (stack_vf, stack_morph, stack_scale,
         stack_targets, stack_tracking) = self._stack_pretess(placed)
        self._apply_variable_fonts(placed, activations, stack_vf)
        self._apply_tracking(placed, activations, stack_tracking)
        self._apply_scale_reflow(placed, activations, stack_scale)
        tol = 0.003 / max(float(v['resolution']), 0.05)
        morph_amounts = self._morph_amounts(placed, activations,
                                            stack_morph, stack_targets)
        fragments = []
        for order_i, p in enumerate(placed):
            morph = morph_amounts.get(order_i) if morph_amounts else None
            if morph is not None and morph[2] > 0.0:
                fragments.append(tessellate_morph_fragment(
                    p, morph[0], morph[1], morph[2],
                    method=int(v.get('morphMethod', 0)),
                    res=max(int(v.get('morphRes', 72)), 24),
                    target_rel=morph[3] if len(morph) > 3 else 1.0))
            else:
                fragments.append(tessellate_glyph(
                    p, tolerance_rel=tol,
                    cap_mode=int(v.get('capMode', 0)),
                    grid_density=float(v.get('gridDensity', 24.0)),
                    force_quads=bool(int(v.get('forceQuads', 0))),
                    rim_loops=min(max(int(v.get('rimLoops', 0)), 0), 3),
                    tri_density=max(float(v.get('triDensity', 0.0)), 0.0),
                    smoothing=min(max(int(v.get('smoothing', 8)), 0), 40)))

        if int(v.get('fxSpace', 1)) == 1:
            # curve space: effector/stack BEFORE the curve — Y offsets
            # become curve normals, rotation is tangent-relative; falloffs
            # act in layout space (X = arc length).
            self._apply_effector(fragments, activations)
            self._apply_modifier_stack(fragments)
            self._apply_curve(fragments)
        else:
            self._apply_curve(fragments)
            self._apply_effector(fragments, activations)
            self._apply_modifier_stack(fragments)

        mode = int(v['outputMode'])
        if mode == 3:                                    # points (replicator)
            return self._payload_points(fragments, activations)
        if mode == 2:                                    # curves
            return self._payload_curves(
                fragments, int(v.get('curveType', 0)))
        depth = float(v['depth']) if mode == 1 else 0.0
        # Subdivision and creasing only make sense on the all-quad caps.
        quads = int(v.get('capMode', 0)) == 1
        subdiv = int(v.get('subdivide', 0)) if quads else 0
        verts, faces, face_mat, face_frag = build_mesh(fragments, depth=depth)
        copies = 2 if depth > 0.0 else 1
        morphs = self._point_morphs(fragments, verts, depth)
        # LAST: the block matrix onto the finished 3D vertices. Everything
        # before it — layout, tessellation, effector, morph, scatter — happened in
        # the label's plane, as the convention requires.
        if apply_block_transforms(fragments, verts, copies=copies):
            # The baked scatter offsets are displacements that Modo
            # adds to the already transformed point — they have to
            # rotate along, otherwise a rotated label explodes across
            # its own plane.
            for vecs in morphs.values():
                rotate_block_offsets(fragments, vecs, copies=copies)
        return {
            'kind': 'faces',
            'subdiv': subdiv,
            'verts': verts,
            'faces': faces,
            'mats': face_mat,
            'sets': _sets_for_faces(fragments, face_frag),
            'wall': _wall_flags(fragments, face_frag, face_mat),
            'weights': self._point_weights(fragments, verts, depth),
            'morphs': morphs,
            'falloff': self._point_falloff(fragments, verts, depth),
            'activation': self._activation_map(fragments, verts, depth,
                                               activations),
        }

    @staticmethod
    def _pick_tags(placed):
        return 'TypeChar_%04d;TypeWord_%03d;TypeLine_%03d' % (
            placed.char_index, placed.word_index, placed.line_index)


    @staticmethod
    def _unique_glyphs(fragments):
        """Unique CHARACTERS in a stable (sorted) order — exactly the order
        can never disagree. "TypeOp" needs five prototypes, not six."""
        return sorted({f.placed.char for f in fragments})

    def _payload_points(self, fragments, activations):
        """Points mode: ONE point per letter at the fragment pivot — the
        replicator bridge. All weight maps come along (one value per
        point) so replicator/particle setups can be driven by order,
        word, line, random or activation.

        TypeOp_Index carries the prototype index: bake the glyph meshes
        every particle picks its own letter. Scatter is applied to the
        PARTICLE here — position, plus rotation and scale as maps — instead
        of moving polygons, which is the whole point of the particle route.
        """
        import math as _math
        verts = []
        glyph_list = self._unique_glyphs(fragments)
        gi = {g: i for i, g in enumerate(glyph_list)}
        scatter = int(self.v.get('writeScatter', 0))
        seed = int(self.v.get('scatterSeed', 1))
        size = float(self.v.get('size', 0.1))
        amp = float(self.v.get('scatterOffset', 2.0)) * size
        rot = _math.radians(float(self.v.get('scatterRotate', 180.0)))
        scl = float(self.v.get('scatterScale', 0.5))
        weights = {'TypeOp_CharOrder': [], 'TypeOp_WordIndex': [],
                   'TypeOp_LineIndex': [], 'TypeOp_Random': [],
                   'TypeOp_Index': [], 'TypeOp_Rotate': [],
                   'TypeOp_Scale': []}
        act_vals = []
        import random as _random
        n_char = max((f.placed.char_index for f in fragments), default=0) + 1
        n_word = max((f.placed.word_index for f in fragments), default=0) + 1
        n_line = max((f.placed.line_index for f in fragments), default=0) + 1
        for frag in fragments:
            xs = [q[0] for q in frag.vertices]
            ys = [q[1] for q in frag.vertices]
            px = (min(xs) + max(xs)) / 2.0
            py = (min(ys) + max(ys)) / 2.0
            pz = frag.z_offset
            p = frag.placed
            ang = 0.0
            fac = 1.0
            if scatter:
                ci = p.char_index
                u = self._rand(ci, seed, 1) * 2.0 - 1.0
                phi = self._rand(ci, seed, 2) * 2.0 * _math.pi
                r = amp * (0.35 + 0.65 * self._rand(ci, seed, 3))
                sq = _math.sqrt(max(1.0 - u * u, 0.0))
                px += r * sq * _math.cos(phi)
                py += r * sq * _math.sin(phi)
                pz += r * u
                ang = (self._rand(ci, seed, 4) * 2.0 - 1.0) * rot
                fac = 1.0 + (self._rand(ci, seed, 5) * 2.0 - 1.0) * scl
            verts.append((px, py, pz))
            # The replicator reads the item map as a FRACTION of 0-1, split by
            # the number of prototypes: with 2 items, >= 0.5 means the second.
            # So item i owns [i/n, (i+1)/n) — we write the middle of that band,
            # as far from both edges as possible, where no rounding can flip it.
            # Integers (0, 1, 2...) meant the map was never read: random letters.
            weights['TypeOp_Index'].append(
                (gi.get(p.char, 0) + 0.5) / float(max(len(glyph_list), 1)))
            weights['TypeOp_Rotate'].append(ang)
            weights['TypeOp_Scale'].append(fac)
            weights['TypeOp_CharOrder'].append(
                p.char_index / max(n_char - 1, 1))
            weights['TypeOp_WordIndex'].append(
                p.word_index / max(n_word - 1, 1))
            weights['TypeOp_LineIndex'].append(
                p.line_index / max(n_line - 1, 1))
            weights['TypeOp_Random'].append(
                _random.Random(1337 + p.char_index).random())
            if activations is not None:
                act_vals.append(activations.get(p.char_index, 0.0))
        maps = dict(weights)
        if act_vals:
            maps['TypeOp_Activation'] = act_vals
        # Particle Feature: mesh-as-particle-source reads the size
        # from a weight map named 'size' — 1.0 = unchanged,
        # scaled letters (scale reflow/modifiers) > 1. Replicators
        # scale their replicates directly from the size wave.
        base = float(self.v.get('size', 0.1)) or 0.1
        maps['size'] = [
            (f.placed.scale * f.placed.font.cap_height) / base
            for f in fragments]
        # One point per fragment — the matrix moves the particle along.
        # TypeOp_Rotate stays the scatter angle about Z; the orientation from
        # the matrix is NOT carried by point mode (there would be no
        # map for it, only a second rotation field per axis).
        apply_block_transforms(fragments, verts,
                               counts=[1] * len(fragments))
        return {
            'kind': 'faces',
            'verts': verts,
            'faces': [],
            'mats': [],
            'sets': [],
            'weights': maps,
            'morphs': {},
            'falloff': {},
            'activation': {},
        }

    def _payload_curves(self, fragments, curve_type=0):
        verts = []
        curves = []          # (indices, material, picktag)
        for frag in fragments:
            base = len(verts)
            verts.extend((x, y, 0.0) for (x, y) in frag.vertices)
            for loop in frag.contour_loops:
                curves.append(([base + i for i in loop],
                               frag.placed.material,
                               self._pick_tags(frag.placed)))
        # Curve OUTPUT (outputMode 2) is not the curve INPUT: here
        # the glyph contours come out as polylines, the matrix applies.
        apply_block_transforms(fragments, verts, copies=1)
        return {'kind': 'curves', 'verts': verts, 'curves': curves,
                'curve_type': int(curve_type)}

    def _point_weights(self, fragments, verts, depth):
        """Quantized maps: every vertex of a fragment carries the same
        value, so native deformers move letters rigidly.
        """
        if not int(self.v.get('writeMaps', 1)) or not fragments:
            return {}
        # values ONCE per fragment, then list multiplication
        # list multiplication instead of a per-vertex loop (previously
        # 4.9M appends + 1.8M max() calls per 5 evals).
        dc = float(max(max(f.placed.char_index for f in fragments), 1))
        dw = float(max(max(f.placed.word_index for f in fragments), 1))
        dl = float(max(max(f.placed.line_index for f in fragments), 1))
        m_char = []
        m_word = []
        m_line = []
        m_rand = []
        copies = 2 if depth > 0.0 else 1     # solid: front + back vertices
        # build_mesh lays the points out PER FRAGMENT (front block, then
        # back block, then the next fragment) — NOT all fronts followed by
        # all backs. Looping copies on the outside produced the right total
        # count (so the assert stayed quiet) but shifted every value onto a
        # foreign point from the second letter on. That is what tore the
        # mesh apart in solid mode.
        for frag in fragments:
            p = frag.placed
            n = len(frag.vertices) * copies
            m_char.extend([p.char_index / dc] * n)
            m_word.extend([p.word_index / dw] * n)
            m_line.extend([p.line_index / dl] * n)
            m_rand.extend(
                [(p.char_index * 2654435761 % 1000003) / 1000002.0] * n)
        maps = {'TypeOp_CharOrder': m_char, 'TypeOp_WordIndex': m_word,
                'TypeOp_LineIndex': m_line, 'TypeOp_Random': m_rand}
        assert all(len(vals) == len(verts) for vals in maps.values())
        return maps


    @staticmethod
    def _rand(char_index, seed, salt):
        """Stable pseudo-random value per fragment in [0, 1)."""
        x = (char_index * 2654435761 + seed * 40503 + salt * 69069) % 1000003
        return x / 1000003.0

    def _point_morphs(self, fragments, verts, depth):
        """Scatter morph bake: every fragment rigidly moved to a random
        position/rotation/scale; a Morph deformer plus the quantized
        maps bring the letters back. Values are relative offsets.
        """
        if not int(self.v.get('writeScatter', 0)) or not fragments:
            return {}
        import math
        seed = int(self.v.get('scatterSeed', 1))
        size = float(self.v.get('size', 0.1))
        amp = float(self.v.get('scatterOffset', 2.0)) * size
        rot = math.radians(float(self.v.get('scatterRotate', 180.0)))
        scl = float(self.v.get('scatterScale', 0.5))

        offsets = []
        copies = 2 if depth > 0.0 else 1
        # build_mesh lays the points out PER FRAGMENT (front block, then
        # back block, then the next fragment) — NOT all fronts followed by
        # all backs. Looping copies on the outside produced the right total
        # count (so the assert stayed quiet) but shifted every value onto a
        # foreign point from the second letter on. That is what tore the
        # mesh apart in solid mode.
        for frag in fragments:
            ci = frag.placed.char_index
            xs = [p[0] for p in frag.vertices]
            ys = [p[1] for p in frag.vertices]
            px = (min(xs) + max(xs)) / 2.0
            py = (min(ys) + max(ys)) / 2.0
            # random: direction (sphere), angle, scale
            u = self._rand(ci, seed, 1) * 2.0 - 1.0        # cos(theta)
            phi = self._rand(ci, seed, 2) * 2.0 * math.pi
            r = amp * (0.35 + 0.65 * self._rand(ci, seed, 3))
            sq = math.sqrt(max(1.0 - u * u, 0.0))
            dx, dy, dz = r * sq * math.cos(phi), r * sq * math.sin(phi), r * u
            ang = (self._rand(ci, seed, 4) * 2.0 - 1.0) * rot
            ca, sa = math.cos(ang), math.sin(ang)
            fac = 1.0 + (self._rand(ci, seed, 5) * 2.0 - 1.0) * scl
            per_point = []
            for (x, y) in frag.vertices:
                lx_, ly_ = (x - px) * fac, (y - py) * fac
                rx = px + lx_ * ca - ly_ * sa
                ry = py + lx_ * sa + ly_ * ca
                per_point.append((rx - x + dx, ry - y + dy, dz))
            for _copy in range(copies):       # front and back share the offset
                offsets.extend(per_point)
        assert len(offsets) == len(verts)
        return {'TypeOp_Scatter': offsets}

    def _point_falloff(self, fragments, verts, depth):
        """Samples the connected falloff at each fragment pivot and bakes
        it as the weight map "TypeOp_Falloff". Sampling happens in
        item-LOCAL coordinates (pmodel.noTransform).
        """
        falloff = self.v.get('_falloff')
        if falloff is None or not fragments:
            return {}
        try:
            values = []
            copies = 2 if depth > 0.0 else 1
            per_frag = {}
            for frag in fragments:
                xs = [p[0] for p in frag.vertices]
                ys = [p[1] for p in frag.vertices]
                pos = ((min(xs) + max(xs)) / 2.0,
                       (min(ys) + max(ys)) / 2.0, 0.0)
                # WeightF(position, pointID, polygonID) — IDs = 0 for
                # purely positional sampling (signature from the live log).
                per_frag[id(frag)] = falloff.WeightF(pos, 0, 0)
            for frag in fragments:                  # per fragment, see above
                values.extend([per_frag[id(frag)]]
                              * len(frag.vertices) * copies)
            assert len(values) == len(verts)
            return {'TypeOp_Falloff': values}
        except Exception:
            _log('Falloff sampling failed:\n%s'
                 % traceback.format_exc())
            return {}


    def _placed_activation(self, placed):
        """Activation 0..1 per letter from falloff (mode 1) or time/type-on
        (mode 2), computed BEFORE tessellation at the metric pivot
        (advance center x half cap height) — so it can also drive the
        variable-font axis. Keys: char_index. None = effector off.
        """
        v = self.v
        mode = int(v.get('fxMode', 0))
        if mode == 0 or not placed:
            return None
        acts = {}
        if mode == 1:
            falloff = v.get('_falloff')
            if falloff is None:
                return None
            for p in placed:
                px = p.x + p.font.advance(p.glyph) * p.scale / 2.0
                py = p.y + p.font.cap_height * p.scale / 2.0
                try:
                    acts[p.char_index] = max(0.0, min(1.0,
                        falloff.WeightF((px, py, 0.0), 0, 0)))
                except Exception:
                    acts[p.char_index] = 0.0
        else:
            t = float(v.get('_time', 0.0))
            start = float(v.get('fxStart', 0.0))
            dur = max(float(v.get('fxDuration', 0.5)), 1e-6)
            stag = float(v.get('fxStagger', 0.05))
            for p in placed:
                a = (t - start - p.char_index * stag) / dur
                acts[p.char_index] = max(0.0, min(1.0, a))
        if int(v.get('fxEase', 1)) == 1:
            for k, a in acts.items():
                acts[k] = a * a * (3.0 - 2.0 * a)
        if int(v.get('fxInvert', 0)):
            for k, a in acts.items():
                acts[k] = 1.0 - a
        return acts


    def _stack_pretess(self, placed):
        """VF weight and morph contributions of the modifier stack, computed
        BEFORE tessellation at metric pivots (consistent with the
        built-in effector). {char_index: delta} per effect."""
        mods = self.v.get('_modifiers') or []
        vf = {}
        mo = {}
        sc = {}
        mt = {}      # char_index -> target CHARACTER (modifier target text)
        tr = {}      # char_index -> tracking delta (meters)
        if not mods or not placed:
            return vf, mo, sc, mt, tr
        t = float(self.v.get('_time', 0.0))
        for m in mods:
            if not int(m.get('modEnable', 1)):
                continue
            w = float(m.get('modVfWeight', 0.0))
            mm = float(m.get('modMorph', 0.0))
            ms = float(m.get('modScaleY', 1.0)) - 1.0
            targets = self._flatten_targets(m.get('modMorphText', ''))
            mtr = float(m.get('modTracking', 0.0))
            want_scale = ms != 0.0 and int(self.v.get('scaleReflow', 0))
            if w == 0.0 and mm == 0.0 and mtr == 0.0 \
                    and not want_scale and not targets:
                continue
            sel_k = 0
            for p in placed:
                if not _mod_selected(m, p):
                    continue
                if targets:
                    # k-th selection -> k-th target character (last one holds)
                    tc = targets[min(sel_k, len(targets) - 1)]
                    mt[p.char_index] = tc
                    sel_k += 1
                pivot = (p.x + p.font.advance(p.glyph) * p.scale / 2.0,
                         p.y + p.font.cap_height * p.scale / 2.0, 0.0)
                a = _mod_activation(m, p, pivot, t)
                if a == 0.0:
                    continue
                if w:
                    vf[p.char_index] = vf.get(p.char_index, 0.0) \
                        + a * w * _mod_rand(m, p.char_index, 10)
                if mm:
                    mo[p.char_index] = mo.get(p.char_index, 0.0) \
                        + a * mm * _mod_rand(m, p.char_index, 11)
                if want_scale:
                    sc[p.char_index] = sc.get(p.char_index, 1.0) \
                        * (1.0 + a * ms * _mod_rand(m, p.char_index, 8))
                if mtr:
                    tr[p.char_index] = tr.get(p.char_index, 0.0) \
                        + a * mtr * _mod_rand(m, p.char_index, 6)
        return vf, mo, sc, mt, tr



    def _apply_tracking(self, placed, activations, stack_tracking):
        """Tracking as an effect: activation x value (meters) is inserted
        AFTER each affected character — neighbors on the same line
        move aside (metric, like scale reflow: no re-wrapping).
        """
        v = self.v
        fx_tr = float(v.get('fxTracking', 0.0)) \
            if int(v.get('fxMode', 0)) else 0.0
        if fx_tr == 0.0 and not stack_tracking:
            return
        deltas = {}
        for p in placed:
            d = stack_tracking.get(p.char_index, 0.0)
            if fx_tr and activations:
                d += fx_tr * activations.get(p.char_index, 0.0)
            if d:
                deltas[p.char_index] = d
        if not deltas:
            return
        lines = {}
        for p in placed:
            lines.setdefault(p.line_index, []).append(p)
        for ps in lines.values():
            ps.sort(key=lambda q: q.x)
            shift = 0.0
            for p in ps:
                p.x += shift
                shift += deltas.get(p.char_index, 0.0)

    def _apply_scale_reflow(self, placed, activations, stack_scale):
        """Scale as a METRIC (scaleReflow option): the factor is applied to
        placed.scale (the glyph grows from the baseline like a larger
        font size) and neighbors on the same line move aside by the
        grown advance. Deliberate limits: no re-wrapping (line
        assignment keeps pass 1 — otherwise the falloff positions
        would feed back), constant line height, left anchor.
        """
        v = self.v
        if not int(v.get('scaleReflow', 0)) or not placed:
            return
        fx_scl = (float(v.get('fxScaleY', 1.0)) - 1.0) \
            if int(v.get('fxMode', 0)) else 0.0
        factors = {}
        for p in placed:
            s = 1.0
            if fx_scl and activations:
                s *= 1.0 + fx_scl * activations.get(p.char_index, 0.0)
            s *= stack_scale.get(p.char_index, 1.0)
            if s < 0.01:
                s = 0.01
            factors[p.char_index] = s
        if all(abs(s - 1.0) < 1e-9 for s in factors.values()):
            return
        lines = {}
        for p in placed:
            lines.setdefault(p.line_index, []).append(p)
        for ps in lines.values():
            ps.sort(key=lambda q: q.x)
            shift = 0.0
            for p in ps:
                s = factors.get(p.char_index, 1.0)
                adv = p.font.advance(p.glyph) * p.scale
                p.x += shift
                if s != 1.0:
                    p.scale *= s
                    shift += adv * (s - 1.0)

    def _apply_variable_fonts(self, placed, activations, stack_vf=None):
        """Pre-tessellation variable font instancing: wght (+wdth) per
        letter, optionally modulated by the activation. Quantized to
        vfStep so the instance cache keeps costs low.
        """
        v = self.v
        stack_vf = stack_vf or {}
        enabled = int(v.get('vfEnable', 0))
        if (not enabled and not stack_vf) or not placed:
            return
        base_w = float(v.get('vfWeight', 400.0))
        width = float(v.get('vfWidth', 100.0))
        fx = float(v.get('vfFxWeight', 0.0))
        step = max(float(v.get('vfStep', 25.0)), 1.0)
        for p in placed:
            var_axes = p.font.variable_axes()
            if not var_axes:
                continue
            if enabled:
                w = base_w
            else:
                # stack effect only: base = axis default
                w = var_axes.get('wght', (0, 400.0, 0))[1]
            if fx and activations and enabled:
                w += activations.get(p.char_index, 0.0) * fx
            w += stack_vf.get(p.char_index, 0.0)
            axes = {}
            if 'wght' in var_axes and (enabled
                                       or p.char_index in stack_vf):
                axes['wght'] = round(w / step) * step
            if enabled and 'wdth' in var_axes \
                    and abs(width - 100.0) > 1e-6:
                axes['wdth'] = round(width / step) * step
            if not axes:
                continue
            try:
                # instance with ORIGINAL scale: the layout stays stable,
                # letters gain weight in place (deliberate
                # decision).
                p.font = type(p.font).get(
                    p.font.path.split('|')[0], axes=axes)
            except Exception:
                _log('VF instancing failed (%s):\n%s'
                     % (p.glyph, traceback.format_exc()))




    def _flatten_targets(self, raw):
        """Morph target text -> list of {'ch', 'font', 'rel'}. A plain
        string yields bare characters (source font, source size). A '{'
        JSON document (Rich Text Editor) carries font and size per run,
        so characters morph into their own style: font family/cut and a
        size factor relative to the item size. Materials and alignment
        of the target are ignored (the fragment keeps its source
        material and position)."""
        raw = str(raw or '')
        base = float(self.v.get('size', 0.1)) or 0.1
        if not raw.lstrip().startswith('{'):
            return [{'ch': c, 'font': None, 'rel': 1.0}
                    for c in raw if not c.isspace()]
        try:
            doc = load_json(raw, base_size=base,
                            base_font=self._style_map()['regular'])
            self._resolve_doc_fonts(doc)
            out = []
            for para in doc.paragraphs:
                for run in para.runs:
                    rel = (run.size / base) if base else 1.0
                    for c in run.text:
                        if not c.isspace():
                            out.append({'ch': c, 'font': run.font,
                                        'rel': rel})
            if not out:
                _log('Morph target document contains no characters — '
                     'letters morph into nothing.')
            return out
        except Exception:
            _log('Morph target document not readable:\n%s'
                 % traceback.format_exc())
            return []


    def _morph_amounts(self, placed, activations, stack_morph=None,
                       stack_targets=None):
        """{order index: (face_b, glyph_b, amount, target_rel)} or None.
        Target = i-th non-space target entry; a shorter target morphs
        the remaining letters into nothing. Default target font = base
        font of the source run (VF instance suffix stripped); JSON
        targets carry their own font and size factor.
        """
        v = self.v
        stack_targets = stack_targets or {}
        # modifiers with their own target text work WITHOUT morphEnable —
        # the modifier path is self-sufficient (morphUseFx only
        # listened to the quick effector).
        if not placed or (not int(v.get('morphEnable', 0))
                          and not stack_targets):
            return None
        item_on = int(v.get('morphEnable', 0))
        targets = self._flatten_targets(v.get('morphText', '')) \
            if item_on else []
        if not targets and not stack_targets \
                and float(v.get('morphAmount', 0.0)) <= 0.0 \
                and not int(v.get('morphUseFx', 0)):
            return None
        from typeop_engine.shaping import FontFace
        use_fx = int(v.get('morphUseFx', 0))
        global_amt = float(v.get('morphAmount', 0.0))
        out = {}
        for i, p in enumerate(placed):
            if use_fx:
                amt = (activations or {}).get(p.char_index, 0.0)
            else:
                amt = global_amt
            amt += (stack_morph or {}).get(p.char_index, 0.0)
            amt = max(0.0, min(1.0, amt))
            face_b = None
            glyph_b = None
            rel = 1.0
            tc = stack_targets.get(p.char_index)
            if tc is None and i < len(targets):
                tc = targets[i]
            elif tc is None and stack_targets and not targets:
                tc = False           # modifier path: unselected rest
            if tc:
                try:
                    fref = tc.get('font') or p.font.path.split('|')[0]
                    face_b = FontFace.get(fref)
                    glyph_b = face_b.glyph_name(tc['ch'])
                    rel = float(tc.get('rel', 1.0))
                except Exception:
                    face_b = None
                    glyph_b = None
            elif tc is False:
                out[i] = (None, None, 0.0, 1.0)
                continue
            out[i] = (face_b, glyph_b, amt, rel)
        return out

    def _apply_curve(self, fragments):
        """Text on curve: the letter center is placed at its layout x
        position as arc length, baseline on the curve, rotated to the
        tangent (XY; curve Z becomes a depth offset). Placement only,
        no distortion.
        """
        curves = self.v.get('_curves')
        if not curves or not fragments:
            return
        import math
        base_idx = int(self.v.get('curveIndex', 0))
        per_line = int(self.v.get('curvePerLine', 0))
        offset = float(self.v.get('curveOffset', 0.0))
        lengths = {}
        clamped = False
        for frag in fragments:
            ci = base_idx + (frag.placed.line_index if per_line else 0)
            ci = min(max(ci, 0), len(curves) - 1)
            curve = curves[ci]
            length = lengths.get(ci)
            if length is None:
                try:
                    length = curve.Length()
                except Exception:
                    _log('Curve %d: Length() failed:\n%s'
                         % (ci, traceback.format_exc()))
                    return
                lengths[ci] = length
            if length <= 1e-9:
                continue
            xs = [p[0] for p in frag.vertices]
            cx = (min(xs) + max(xs)) / 2.0
            py = frag.placed.y                      # baseline anchor
            # per-line curves: arc position is the LINE-local x
            # position; the line baseline (py) moves onto the curve.
            t = (offset + cx) / length
            if t < 0.0 or t > 1.0:
                t = min(max(t, 0.0), 1.0)
                clamped = True
            try:
                curve.SetLenFraction(t)
                pos = curve.Position()
                tan = curve.Tangent()
            except Exception:
                _log('Curve: sampling failed (SetLenFraction/'
                     'Position/Tangent):\n%s' % traceback.format_exc())
                return
            ang = math.atan2(tan[1], tan[0])
            ca, sa = math.cos(ang), math.sin(ang)
            frag.vertices = [
                (pos[0] + (x - cx) * ca - (y - py) * sa,
                 pos[1] + (x - cx) * sa + (y - py) * ca)
                for (x, y) in frag.vertices]
            frag.z_offset += pos[2]
        if clamped:
            _log('Text longer than curve - clamped at the end '
                 '(adjust curveOffset/size)')

    def _apply_effector(self, fragments, acts):
        """Rigid transform per pivot GROUP about its common pivot,
        proportional to the activation — the built-in text effector.

        fxPivot picks the unit: character (as before), word, line,
        block or all. The activation of a group is the MEAN
        of its members — only a shared value moves the group
        rigidly, and for the unit "character" the mean over one
        member is exactly the old value.
        """
        if acts is None:
            return None
        import math
        v = self.v
        ox = float(v.get('fxOffsetX', 0.0))
        oy = float(v.get('fxOffsetY', 0.0))
        oz = float(v.get('fxOffsetZ', 0.0))
        rot = math.radians(float(v.get('fxRotate', 0.0)))
        scl = (float(v.get('fxScaleX', 1.0)),
               float(v.get('fxScaleY', 1.0)),
               float(v.get('fxScaleZ', 1.0)))
        if int(v.get('scaleReflow', 0)):
            # Y already ran as metric; X/Z stay deformation
            scl = (scl[0], 1.0, scl[2])
        rx = math.radians(float(v.get('fxRotateX', 0.0)))
        ry = math.radians(float(v.get('fxRotateY', 0.0)))
        for _key, frags in group_fragments(fragments,
                                           int(v.get('fxPivot', 0))):
            a = sum(acts.get(f.placed.char_index, 0.0)
                    for f in frags) / float(len(frags))
            if a <= 0.0:
                continue
            rigid_transform_group(frags, a, ox, oy, oz, rot, scl,
                                  rx=rx, ry=ry)
        return acts

    def _apply_modifier_stack(self, fragments):
        """Applies connected Text Modifiers in graph order. Selector
        (characters/words/lines, from/to) -> activation (constant,
        time or own falloff) -> effect x strength, additive AFTER the
        built-in effector.
        """
        import math
        mods = self.v.get('_modifiers') or []
        if not mods or not fragments:
            return
        t = float(self.v.get('_time', 0.0))
        reflow = int(self.v.get('scaleReflow', 0))
        for m in mods:
            if not int(m.get('modEnable', 1)):
                continue
            neutral_scale = (
                abs(float(m.get('modScaleX', 1.0)) - 1.0) < 1e-9
                and abs(float(m.get('modScaleY', 1.0)) - 1.0) < 1e-9
                and abs(float(m.get('modScaleZ', 1.0)) - 1.0) < 1e-9)
            if not (m.get('modOffsetX') or m.get('modOffsetY')
                    or m.get('modOffsetZ') or m.get('modRotate')
                    or m.get('modRotateX') or m.get('modRotateY')
                    or not neutral_scale):
                continue                      # pure VF/morph modifiers
            rot = math.radians(float(m.get('modRotate', 0.0)))
            unit = int(m.get('modPivot', 0))
            for gkey, frags in group_fragments(fragments, unit):
                # A group moves as soon as ANY member passes
                # the selector: "rotate the line that character 5
                # is on" can be expressed that way. For a random pick of
                # WHOLE words set both scope and pivot to Words.
                sel = [f for f in frags if _mod_selected(m, f.placed)]
                if not sel:
                    continue
                # activation = mean over the members. A
                # shared value is the condition for rigidity; for the
                # unit "character" the group has exactly one member and
                # the mean is exactly the old single value.
                a = 0.0
                for f in frags:
                    xs = [q[0] for q in f.vertices]
                    ys = [q[1] for q in f.vertices]
                    pivot = ((min(xs) + max(xs)) / 2.0,
                             (min(ys) + max(ys)) / 2.0, f.z_offset)
                    a += _mod_activation(m, f.placed, pivot, t)
                a /= float(len(frags))
                if a == 0.0:
                    continue
                # random multipliers keyed on the GROUP index, not the
                # character index — otherwise every member would pull in a different
                # direction and the group would tear apart. For the unit
                # "character" the group index is the character index.
                ci = gkey
                sy = 1.0 if reflow \
                    else 1.0 + (float(m.get('modScaleY', 1.0)) - 1.0) \
                    * _mod_rand(m, ci, 8)
                scl3 = (1.0 + (float(m.get('modScaleX', 1.0)) - 1.0)
                        * _mod_rand(m, ci, 7),
                        sy,
                        1.0 + (float(m.get('modScaleZ', 1.0)) - 1.0)
                        * _mod_rand(m, ci, 9))
                rigid_transform_group(
                    frags, a,
                    float(m.get('modOffsetX', 0.0)) * _mod_rand(m, ci, 0),
                    float(m.get('modOffsetY', 0.0)) * _mod_rand(m, ci, 1),
                    float(m.get('modOffsetZ', 0.0)) * _mod_rand(m, ci, 2),
                    rot * _mod_rand(m, ci, 5),
                    scl3,
                    rx=math.radians(float(m.get('modRotateX', 0.0)))
                    * _mod_rand(m, ci, 3),
                    ry=math.radians(float(m.get('modRotateY', 0.0)))
                    * _mod_rand(m, ci, 4))

    def _activation_map(self, fragments, verts, depth, activations):
        """Bakes the activation as an additional weight map so shading
        (fade/glow) runs in sync with the motion from one source.
        """
        if activations is None or not fragments:
            return {}
        values = []
        copies = 2 if depth > 0.0 else 1
        for frag in fragments:                      # per fragment, see above
            values.extend([activations.get(frag.placed.char_index, 0.0)]
                          * len(frag.vertices) * copies)
        assert len(values) == len(verts)
        return {'TypeOp_Activation': values}

    # -- Modo write path -----------------------------------------------------

    def mop_Evaluate(self, mesh_obj, type_, mode):
        if not _ENGINE_OK:
            _log('Engine not loaded - see startup traceback in the event log')
            return
        ident = self.v.get('_ident', '')
        try:
            payload = self._build_payload()
            _LAST_GOOD[ident] = payload
        except Exception:
            _log('Document/engine error:\n%s' % traceback.format_exc())
            payload = _LAST_GOOD.get(ident)
            if payload is None:
                return                     # never valid yet: create nothing
            _log('-> keeping the last valid state')
        try:
            self._write(mesh_obj, payload)
        except Exception:
            _log('Mesh write error:\n%s' % traceback.format_exc())

    def _write(self, mesh_obj, payload):
        mesh = lx.object.Mesh(mesh_obj)
        if not mesh.test():
            return
        point = lx.object.Point(mesh.PointAccessor())
        poly = lx.object.Polygon(mesh.PolygonAccessor())

        point_ids = [point.New(tuple(pos)) for pos in payload['verts']]
        edit_flags = lx.symbol.f_MESHEDIT_GEOMETRY

        if payload['kind'] == 'curves':
            edit_flags |= self._write_curves(poly, point_ids, payload)
        else:
            edit_flags |= self._write_faces(poly, point_ids, payload)
            all_weights = dict(payload.get('weights') or {})
            all_weights.update(payload.get('falloff') or {})
            all_weights.update(payload.get('activation') or {})
            edit_flags |= self._write_weights(mesh, point, point_ids,
                                              all_weights)
            edit_flags |= self._write_morphs(mesh, point, point_ids,
                                             payload.get('morphs') or {})
        mesh.SetMeshEdits(edit_flags)

    def _new_poly(self, poly, ptype, ids):
        st = lx.object.storage()            # WITHOUT arguments (verified fix)
        st.setType('p')
        st.setSize(len(ids))
        st.set(tuple(ids))
        return poly.New(ptype, st, len(ids), 0)

    def _tag(self, poly, pid, material, picktag):
        poly.Select(pid)                    # New() does NOT select reliably
        stag = lx.object.StringTag(poly)
        stag.Set(lx.symbol.i_POLYTAG_MATERIAL, material)
        if picktag and int(self.v.get('writeSets', 1)):
            stag.Set(lx.symbol.i_POLYTAG_PICK, picktag)

    def _add_pick(self, poly, pid, name):
        """Attach an ADDITIONAL pick tag to a polygon. Same StringTag path as
        the per-letter sets that already work — polygon accessor only, never
        the edge accessor that crashed."""
        try:
            poly.Select(pid)
            lx.object.StringTag(poly).Set(lx.symbol.i_POLYTAG_PICK, name)
        except Exception:
            pass

    def _write_faces(self, poly, point_ids, payload):
        # Subdivision straight from the meshop — no need to hit Tab on the
        # result (which a meshop result would not keep anyway).
        sd = int(payload.get('subdiv', 0))
        ptype = lx.symbol.iPTYP_PSUB if sd else lx.symbol.iPTYP_FACE
        walls = payload.get('wall') or [False] * len(payload['faces'])
        rim_on = int(self.v.get('rimSet', 1))
        for face, mat, pick, is_wall in zip(payload['faces'], payload['mats'],
                                            payload['sets'], walls):
            pid = self._new_poly(poly, ptype,
                                 [point_ids[i] for i in face])
            self._tag(poly, pid, mat, pick)
            # Wall faces also go into a 'TypeOp_Rim' pick set. Select that set
            # in Modo, convert to its boundary edges, and drop an Edge Weight
            # meshop on them — the crease we could not write from Python,
            # reached entirely through the polygon tag path that already works.
            if is_wall and rim_on:
                self._add_pick(poly, pid, 'TypeOp_Rim')
        return lx.symbol.f_MESHEDIT_POL_TAGS

    def _write_curves(self, poly, point_ids, payload):
        # Polylines by default: iPTYP_CURVE interpolates smoothly through
        # the points, which rounds off every corner of the typeface.
        ptype = (lx.symbol.iPTYP_CURVE if payload.get('curve_type')
                 else lx.symbol.iPTYP_LINE)
        for indices, mat, pick in payload['curves']:
            ids = [point_ids[i] for i in indices]
            ids.append(ids[0])              # close the curve
            pid = self._new_poly(poly, ptype, ids)
            self._tag(poly, pid, mat, pick)
        return lx.symbol.f_MESHEDIT_POL_TAGS

    def _write_weights(self, mesh, point, point_ids, weights):
        if not weights:
            return 0
        try:
            map_acc = lx.object.MeshMap(mesh.MeshMapAccessor())
            # SetMapValue requires a storage buffer, not a tuple
            # (IES-verified pattern: lx.object.storage('f', 1)).
            buf = lx.object.storage('f', 1)
            # The replicator's item map is its OWN vmap type (pitm), not a
            # weight map — a weight map is simply invisible to it, which is
            # why the prototypes came out in random order.
            pitm = getattr(lx.symbol, 'i_VMAP_PITM', 'pitm')
            for name, values in weights.items():
                vtype = pitm if name == 'TypeOp_Index' \
                    else lx.symbol.i_VMAP_WEIGHT
                map_id = map_acc.New(vtype, name)                    # type first!
                for pid, val in zip(point_ids, values):
                    point.Select(pid)
                    buf.set((val,))
                    point.SetMapValue(map_id, buf)
            return lx.symbol.f_MESHEDIT_MAP_OTHER
        except Exception:
            _log('Weight maps failed (geometry stays intact):\n%s'
                 % traceback.format_exc())
            return 0


    def _write_morphs(self, mesh, point, point_ids, morphs):
        if not morphs:
            return 0
        try:
            map_acc = lx.object.MeshMap(mesh.MeshMapAccessor())
            buf = lx.object.storage('f', 3)
            morph_type = getattr(lx.symbol, 'i_VMAP_MORPH', lx.symbol.i_VMAP_WEIGHT)
            for name, offsets in morphs.items():
                map_id = map_acc.New(morph_type, name)
                for pid, off in zip(point_ids, offsets):
                    point.Select(pid)
                    buf.set(off)
                    point.SetMapValue(map_id, buf)
            return lx.symbol.f_MESHEDIT_MAP_OTHER
        except Exception:
            _log('Morph map failed (geometry stays intact):\n%s'
                 % traceback.format_exc())
            return 0

# ===========================================================================
# 4) Modifier + 5) EvalModifier
# ===========================================================================

class TypeOpModifier(lxifc.Modifier):

    def __init__(self, item, evaluation):
        self._item = lx.object.Item(item)
        self._eval = lx.object.Evaluation(evaluation)
        self._attr = lx.object.Attributes(evaluation)
        # order exactly = CHANNELS; a failed AddChannelName
        # would corrupt the index bookkeeping -> deliberately without try.
        self._idx = [self._eval.AddChannelName(self._item, name,
                                               lx.symbol.fECHAN_READ)
                     for name, _t, _d in CHANNELS]
        self._out = self._eval.AddChannelName(
            self._item, lx.symbol.sICHAN_MESHOP_OBJ, lx.symbol.fECHAN_WRITE)
        self._idx_time = self._eval.ReadTime()
        # falloff input: when a falloff item hangs on the graph,
        # its object channel is registered as a dependency
        # Every step is guarded individually - if something fails,
        # the meshop simply carries on without falloff.
        self._falloff_idx = None
        self._falloff_graph = None
        self._falloff_cnt = 0
        try:
            # scene access verbatim as in pymop: Item.Context(), GraphLookup
            # directly on it.
            scene = self._item.Context()
            self._falloff_graph = lx.object.ItemGraph(
                scene.GraphLookup('typeop.falloff'))
            self._falloff_cnt = self._falloff_graph.RevCount(self._item)
            if self._falloff_cnt > 0:
                src_item = lx.object.Item(
                    self._falloff_graph.RevByIndex(self._item, 0))
                chan_name = getattr(lx.symbol, 'sICHAN_FALLOFF_FALLOFF',
                                    'falloff')
                self._falloff_idx = self._eval.AddChannelName(
                    src_item, chan_name, lx.symbol.fECHAN_READ)
                _log('Falloff input connected: %s' % src_item.Ident())
        except Exception:
            self._falloff_idx = None
            _log('Falloff input not readable:\n%s'
                 % traceback.format_exc())
        self._curve_idx = None
        self._curve_graph = None
        self._curve_cnt = 0
        try:
            scene = self._item.Context()
            self._curve_graph = lx.object.ItemGraph(
                scene.GraphLookup('typeop.curve'))
            self._curve_cnt = self._curve_graph.RevCount(self._item)
            if self._curve_cnt > 0:
                mesh_item = lx.object.Item(
                    self._curve_graph.RevByIndex(self._item, 0))
                chan = getattr(lx.symbol, 'sICHAN_MESH_CURVE_GROUP',
                               'crvGroup')
                self._curve_idx = self._eval.AddChannelName(
                    mesh_item, chan, lx.symbol.fECHAN_READ)
                _log('Curve input connected: %s' % mesh_item.Ident())
        except Exception:
            self._curve_idx = None
            _log('Curve input not readable:\n%s' % traceback.format_exc())
        self._mods_graph = None
        self._mods_cnt = 0
        self._mod_idx = []          # [(ident, {channel: eval_index})]
        try:
            scene = self._item.Context()
            self._mods_graph = lx.object.ItemGraph(
                scene.GraphLookup(MODIFIERS_GRAPH))
            self._mods_cnt = self._mods_graph.RevCount(self._item)
            self._modfall_cnt = 0
            fall_graph = lx.object.ItemGraph(
                scene.GraphLookup(MOD_FALLOFF_GRAPH))
            chan_fall = getattr(lx.symbol, 'sICHAN_FALLOFF_FALLOFF',
                                'falloff')
            for mi in range(self._mods_cnt):
                mod_item = lx.object.Item(
                    self._mods_graph.RevByIndex(self._item, mi))
                idx = {}
                for name, _t, _d in EFFECTOR_CHANNELS:
                    idx[name] = self._eval.AddChannelName(
                        mod_item, name, lx.symbol.fECHAN_READ)
                # indirect dependency: read the falloff ON THE MODIFIER
                fidx = None
                try:
                    fcnt = fall_graph.RevCount(mod_item)
                    self._modfall_cnt += fcnt
                    if fcnt > 0:
                        fall_item = lx.object.Item(
                            fall_graph.RevByIndex(mod_item, 0))
                        fidx = self._eval.AddChannelName(
                            fall_item, chan_fall, lx.symbol.fECHAN_READ)
                except Exception:
                    fidx = None
                idx['__falloff__'] = fidx
                self._mod_idx.append((mod_item.Ident(), idx))
            if self._mods_cnt:
                _log('Text modifiers connected: %d' % self._mods_cnt)
        except Exception:
            self._mod_idx = []
            _log('Modifier stack not readable:\n%s'
                 % traceback.format_exc())

    def mod_Test(self, item, index):
        # pyMop pattern (THE fix for "input arrives but does nothing"):
        # If the number of graph connections changes, the modifier MUST
        # must be re-allocated so __init__ registers the falloff
        # channel as a dependency. True = old modifier persists.
        try:
            if self._falloff_graph is not None and \
                    self._falloff_graph.RevCount(item) != self._falloff_cnt:
                return False
            if self._curve_graph is not None and \
                    self._curve_graph.RevCount(item) != self._curve_cnt:
                return False
            if self._mods_graph is not None:
                if self._mods_graph.RevCount(item) != self._mods_cnt:
                    return False
                scene = lx.object.Item(item).Context()
                fall_graph = lx.object.ItemGraph(
                    scene.GraphLookup(MOD_FALLOFF_GRAPH))
                total = 0
                for mi in range(self._mods_cnt):
                    mod_item = self._mods_graph.RevByIndex(item, mi)
                    total += fall_graph.RevCount(mod_item)
                if total != getattr(self, '_modfall_cnt', 0):
                    return False
        except Exception:
            pass
        return True

    def mod_Evaluate(self):
        values = {'_ident': self._item.Ident()}
        try:
            values['_time'] = self._attr.GetFlt(self._idx_time)
        except Exception:
            values['_time'] = 0.0
        if len(self._idx) != len(CHANNELS):
            # zip() would silently truncate to the shorter list
            # here — and since new channels are APPENDED AT THE END,
            # exactly those would drop out first. A missing value
            # later lets the .get() default win, which looks like a
            # switch that does nothing.
            _log_once('Channel index mismatch: %d indices for %d channels '
                      '- the item is older than the kit. Recreate the '
                      'item or reload the scene.'
                      % (len(self._idx), len(CHANNELS)))
        for (name, ctype, _d), idx in zip(CHANNELS, self._idx):
            if ctype == 's':
                values[name] = self._attr.GetString(idx)
            elif ctype in ('i', 'b'):
                values[name] = self._attr.GetInt(idx)
            else:
                values[name] = self._attr.GetFlt(idx)
        if self._falloff_idx is not None:
            try:
                ref = lx.object.ValueReference(
                    self._attr.Value(self._falloff_idx, False))
                fall = lx.object.Falloff(ref.GetObject())
                if fall.test():
                    values['_falloff'] = fall
            except Exception:
                _log('Falloff object not evaluable:\n%s'
                     % traceback.format_exc())
        mods = []
        for _ident, idx in self._mod_idx:
            params = {}
            try:
                for name, ctype, _d in EFFECTOR_CHANNELS:
                    if ctype in ('i', 'b'):
                        params[name] = self._attr.GetInt(idx[name])
                    elif ctype == 's':
                        params[name] = self._attr.GetString(idx[name])
                    else:
                        params[name] = self._attr.GetFlt(idx[name])
                fidx = idx.get('__falloff__')
                if fidx is not None:
                    try:
                        ref = lx.object.ValueReference(
                            self._attr.Value(fidx, 0))
                        fall = lx.object.Falloff(ref.GetObject())
                        if fall.test():
                            params['_falloff'] = fall
                    except Exception:
                        _log('Modifier falloff not readable:\n%s'
                             % traceback.format_exc())
                mods.append(params)
            except Exception:
                _log('Modifier channels not readable:\n%s'
                     % traceback.format_exc())
        values['_modifiers'] = mods
        if self._curve_idx is not None:
            try:
                # pyMop verbatim: CurveGroup object channel of the mesh,
                # ValueReference -> GetObject -> CurveGroup -> ByIndex(0).
                ref = lx.object.ValueReference(
                    self._attr.Value(self._curve_idx, 0))
                group = lx.object.CurveGroup(ref.GetObject())
                if group.test() and group.Count() > 0:
                    curves = []
                    for ci in range(group.Count()):
                        try:
                            curves.append(lx.object.Curve(
                                group.ByIndex(ci)))
                        except AttributeError:
                            curves.append(lx.object.Curve(
                                group.CurveByIndex(ci)))
                    values['_curves'] = curves
                elif group.test():
                    _log('Curve input: mesh contains no curves')
            except Exception:
                _log('Curve object not evaluable:\n%s'
                     % traceback.format_exc())
        op = TypeOpOperation(values)
        lx.object.ValueReference(
            self._attr.Value(self._out, True)).SetObject(op)




def _first_curve(mesh):
    """Curves of a mesh via MeshService.CurveGroupFromMesh. The matrix
    signature varies between API versions — candidates are tried.
    """
    svc = lx.service.Mesh()
    group = None
    for ident in (((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                  ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0),
                   (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0)),
                  None):
        try:
            group = svc.CurveGroupFromMesh(mesh, ident) if ident is not None \
                else svc.CurveGroupFromMesh(mesh)
            break
        except Exception:
            continue
    if group is None:
        _log('CurveGroupFromMesh: no signature accepted')
        return None
    try:
        cg = lx.object.CurveGroup(group)
        if cg.Count() < 1:
            _log('Curve input: mesh contains no curves')
            return None
        try:
            return lx.object.Curve(cg.ByIndex(0))
        except AttributeError:
            return lx.object.Curve(cg.CurveByIndex(0))
    except Exception:
        _log('CurveGroup not readable:\n%s' % traceback.format_exc())
        return None

class TypeOpEvalModifier(lxifc.EvalModifier):

    def __init__(self):
        self._type = lx.service.Scene().ItemTypeLookup(SERVER)

    def eval_Reset(self, scene):
        self._scene = lx.object.Scene(scene)
        self._index = 0
        self._count = self._scene.ItemCount(self._type)

    def eval_Next(self):
        if self._index >= self._count:
            return (0, 0)
        item = self._scene.ItemByIndex(self._type, self._index)
        self._index += 1
        return (item, 0)

    def eval_Alloc(self, item, index, evaluation):
        return TypeOpModifier(lx.object.Item(item),
                              lx.object.Evaluation(evaluation))


# ===========================================================================
# commands: onboarding + file handling
# ===========================================================================

def _add_meshop(server):
    """Attach a mesh operation to the current mesh item.

    `mesh.op.add` does not exist ("command could not be found") — written from
    memory, never verified, and broken the whole time. Modo's own add-operator
    uses meshop.create. Candidates are tried in order; if none lands we log a
    usable message instead of failing silently.
    """
    last = None
    for cmd in ('meshop.create {%s}' % server,
                'meshop.create %s' % server,
                'mesh.op.add {%s}' % server):
        try:
            lx.eval(cmd)
            return True
        except Exception as exc:
            last = '%s -> %s' % (cmd, exc)
    _log('could not attach the mesh operation (%s); add it from the '
         'add-operator browser instead' % last)
    return False


def _selected_typeop():
    """First selected item of the TypeOp type (or None)."""
    try:
        for item in lxu.select.ItemSelection().current():
            it = lx.object.Item(item)
            if it.test() and lx.service.Scene().ItemTypeName(
                    it.Type()) == SERVER:
                return it
    except Exception:
        pass
    return None


class CmdNewRichText(lxu.command.BasicCommand):
    """typeop.newRichText — creates a mesh and attaches the TypeOp op
    (one click to the first text).
    """

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        try:
            lx.eval('item.create mesh')
            lx.eval('item.name "TypeOp" item')
            _add_meshop(SERVER)
            _log('TypeOp setup created')
        except Exception:
            _log('newRichText failed:\n%s' % traceback.format_exc())
            lx.eval('dialog.setup error')
            lx.eval('dialog.title "TypeOp"')
            lx.eval('dialog.msg "Setup failed - see the event log"')
            lx.eval('dialog.open')


class CmdBrowse(lxu.command.BasicCommand):
    """typeop.browse channel:<name> title:<title> — file dialog, writes the
    chosen path into the string channel of the selected TypeOp item."""

    def __init__(self):
        lxu.command.BasicCommand.__init__(self)
        self.dyna_Add('channel', lx.symbol.sTYPE_STRING)
        self.dyna_Add('title', lx.symbol.sTYPE_STRING)

    def cmd_Flags(self):
        return lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        channel = self.dyna_String(0, 'filePath')
        title = self.dyna_String(1, 'Choose file')
        item = _selected_typeop()
        if item is None:
            _log('browse: no TypeOp item selected')
            return
        try:
            lx.eval('dialog.setup fileOpen')
            lx.eval('dialog.title "%s"' % title)
            lx.eval('dialog.open')
        except RuntimeError:
            return                       # user cancelled — not an error
        try:
            path = lx.eval('dialog.result ?')
            if path:
                lx.eval('item.channel %s "%s" item:{%s}'
                        % (channel, path, item.Ident()))
        except Exception:
            _log('browse failed:\n%s' % traceback.format_exc())






# ---------------------------------------------------------------------------
# Font dropdown: query command with popup (pattern as in plasticity.importMode,
# field-verified on this Modo build; SDK tutorial "Pop-up List Choice")
# ---------------------------------------------------------------------------

_FONT_LIST = None            # [display name, ...]; index 0 = kit default
_FONT_DEFAULT = '(Kit default: DejaVu)'


def _font_list():
    global _FONT_LIST
    if _FONT_LIST is None:
        try:
            from typeop_engine import fontindex
            names = fontindex.families(extra_dirs=(_FONTS,), log=_log)
        except Exception:
            _log('Font index failed:\n%s' % traceback.format_exc())
            names = []
        _FONT_LIST = [_FONT_DEFAULT] + names
    return _FONT_LIST


class _FontPopup(lxifc.UIValueHints):
    def __init__(self, items):
        self._items = items

    def uiv_Flags(self):
        return lx.symbol.fVALHINT_POPUPS

    def uiv_PopCount(self):
        return len(self._items)

    def uiv_PopUserName(self, index):
        return self._items[index]

    def uiv_PopInternalName(self, index):
        return self._items[index]


class CmdSetFont(lxu.command.BasicCommand):
    """typeop.setFont slot:<channel> font:? — dropdown of all system fonts
    (font index); writes the chosen name into the font channel of the
    selected Rich Text item. Index 0 clears the channel (kit default)."""

    def __init__(self):
        lxu.command.BasicCommand.__init__(self)
        self.dyna_Add('slot', lx.symbol.sTYPE_STRING)
        self.dyna_Add('font', lx.symbol.sTYPE_INTEGER)
        self.basic_SetFlags(1, lx.symbol.fCMDARG_QUERY)

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def arg_UIValueHints(self, index):
        if index == 1:
            return _FontPopup(_font_list())

    def basic_Execute(self, msg, flags):
        slot = self.dyna_String(0, 'fontRegular')
        choice = self.dyna_Int(1, 0)
        item = _selected_typeop()
        if item is None:
            return
        items = _font_list()
        value = '' if choice <= 0 or choice >= len(items) else items[choice]
        try:
            lx.eval('item.channel %s "%s" item:{%s}'
                    % (slot, value, item.Ident()))
        except Exception:
            _log('setFont failed:\n%s' % traceback.format_exc())

    def cmd_Query(self, index, vaQuery):
        if index != 1:
            return lx.result.OK
        va = lx.object.ValueArray(vaQuery)
        current = 0
        item = _selected_typeop()
        if item is not None:
            try:
                slot = self.dyna_String(0, 'fontRegular')
                value = (lx.eval('item.channel %s ? item:{%s}'
                                 % (slot, item.Ident())) or '').strip().lower()
                if value:
                    for i, name in enumerate(_font_list()):
                        if name.lower() == value:
                            current = i
                            break
            except Exception:
                pass
        va.AddInt(current)
        return lx.result.OK


class CmdFonts(lxu.command.BasicCommand):
    """typeop.fonts pattern:<filter> — lists the system fonts usable by
    name in the event log (font index).
    """

    def __init__(self):
        lxu.command.BasicCommand.__init__(self)
        self.dyna_Add('pattern', lx.symbol.sTYPE_STRING)
        self.basic_SetFlags(0, lx.symbol.fCMDARG_OPTIONAL)

    def basic_Execute(self, msg, flags):
        pattern = self.dyna_String(0, '') if self.dyna_IsSet(0) else ''
        try:
            from typeop_engine import fontindex
            names = fontindex.families(pattern, extra_dirs=(_FONTS,),
                                       log=_log)
            _log('%d font names%s:' % (len(names),
                 ' for "%s"' % pattern if pattern else ''))
            for name in names[:60]:
                _log('  %s' % name)
            if len(names) > 60:
                _log('  ... (%d more - pass a pattern)'
                     % (len(names) - 60))
        except Exception:
            _log('typeop.fonts failed:\n%s' % traceback.format_exc())


class CmdReload(lxu.command.BasicCommand):
    """typeop.reload — forces re-evaluation (file mode): increments
    the reload counter of the selected TypeOp item."""

    def cmd_Flags(self):
        return lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        item = _selected_typeop()
        if item is None:
            _log('reload: no TypeOp item selected')
            return
        try:
            current = lx.eval('item.channel reload ? item:{%s}'
                              % item.Ident()) or 0
            lx.eval('item.channel reload %d item:{%s}'
                    % (int(current) + 1, item.Ident()))
        except Exception:
            _log('reload failed:\n%s' % traceback.format_exc())




class CmdPresetTypeOn(lxu.command.BasicCommand):
    """typeop.presetTypeOn — complete type-on setup in one click: mesh +
    TypeOp + time effector (letters appear one after another).
    """

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        try:
            lx.eval('item.create mesh')
            lx.eval('item.name "Type-On Text" item')
            _add_meshop(SERVER)
            for chan, val in (('text', '"Type-On!"'), ('fxMode', '2'),
                              ('fxInvert', '1'), ('fxScaleY', '0.0'), ('fxScaleX', '0.0'),
                              ('fxOffsetY', '-0.05'), ('fxDuration', '0.4'),
                              ('fxStagger', '0.08'), ('outputMode', '1')):
                lx.eval('item.channel %s %s' % (chan, val))
            _log('Preset Type-On created - press Play!')
        except Exception:
            _log('presetTypeOn failed:\n%s' % traceback.format_exc())


class CmdPresetWave(lxu.command.BasicCommand):
    """typeop.presetWave — falloff wave setup: Rich Text + radial falloff
    on the effector input; push the falloff through the text."""

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        try:
            lx.eval('item.create mesh')
            lx.eval('item.name "Wave Text" item')
            _add_meshop(SERVER)
            for chan, val in (('text', '"The wave rolls on"'),
                              ('fxMode', '1'), ('fxOffsetY', '0.06'),
                              ('fxRotate', '15.0'), ('frameWidth', '0')):
                lx.eval('item.channel %s %s' % (chan, val))
            typeop_ident = None
            for it in lxu.select.ItemSelection().current():
                it = lx.object.Item(it)
                if lx.service.Scene().ItemTypeName(it.Type()) == SERVER:
                    typeop_ident = it.Ident()
            fall_ident = None
            for type_name in ('falloff.radial', 'radialFalloff', 'falloff'):
                try:
                    lx.eval('item.create %s' % type_name)
                    fall_ident = lx.eval('item.name ? item') or type_name
                    fall_ident = lx.eval('query sceneservice selection ? '
                                         'item') or fall_ident
                    break
                except Exception:
                    continue
            if typeop_ident and fall_ident:
                try:
                    lx.eval('item.link %s {%s} {%s}'
                            % (FALLOFF_GRAPH, fall_ident, typeop_ident))
                    _log('Preset Wave created - move the falloff!')
                    return
                except Exception:
                    pass
            _log('Preset Wave: please connect the falloff manually in the Schematic to the '
                 '"Falloff Input" (auto-link not available on this '
                 'version)')
        except Exception:
            _log('presetWave failed:\n%s' % traceback.format_exc())




# ===========================================================================
# V4 step 1: Text Modifier — lightweight item type without geometry
# Text Modifier item. Blocks: selector /
# activation / effect / strength. First version deliberately lean:
# activation constant or time (falloff per modifier = step 2),
# blend Add only.
# ===========================================================================

EFFECTOR_SERVER = 'typeop.effector'
MODIFIERS_GRAPH = 'typeop.modifiers'
MOD_FALLOFF_GRAPH = 'typeop.modfalloff'

EFFECTOR_CHANNELS = (
    ('modEnable',    'b', 1),
    ('modStrength',  'f', 1.0),
    # Selector
    ('modScope',     'i', 0),      # 0 characters / 1 words / 2 lines
    ('modStart',     'i', 0),
    ('modEnd',       'i', -1),     # -1 = to the end
    # Activation
    ('modMode',      'i', 0),      # 0 constant / 1 time
    ('modTStart',    'f', 0.0),
    ('modTDur',      'f', 0.5),
    ('modTStagger',  'f', 0.05),
    ('modEase',      'b', 1),
    ('modInvert',    'b', 0),
    # Effect (default visible right away: slight Y offset)
    # random selector: fraction of the selected elements (seed-stable)
    ('modRandom',    'p', 1.0),
    ('modRandomize', 'p', 0.0),    # scatter: effect random per letter/component
    ('modSeed',      'i', 1),
    ('modOffsetX',   'd', 0.0),
    ('modOffsetY',  'd', 0.0),
    ('modOffsetZ',   'd', 0.0),
    ('modRotate',    'f', 0.0),
    ('modRotateX',   'f', 0.0),
    ('modRotateY',   'f', 0.0),
    ('modScaleX',    'p', 1.0),    # percent, 100% = neutral
    ('modScaleY',    'p', 1.0),
    ('modScaleZ',    'p', 1.0),
    ('modTracking',  'd', 0.0),    # tracking delta x activation
    # premium effects: variable font weight and morph amount
    ('modVfWeight',  'f', 0.0),    # a * value onto the wght axis
    ('modMorph',     'f', 0.0),    # a * value onto the morph amount (0..1)
    ('modMorphText', 's', ''),     # own target text PER MODIFIER
    # pivot unit: what things are rotated/moved ABOUT. Orthogonal to
    # modScope, which only picks WHICH elements are affected.
    ('modPivot',     'i', 0),      # 0 character / 1 word / 2 line / 3 block / 4 all
)


class TypeOpEffectorInstance(lxifc.PackageInstance):
    pass


class TypeOpEffectorPackage(lxifc.Package):

    def pkg_SetupChannels(self, add_channel):
        ac = lx.object.AddChannel(add_channel)
        for name, ctype, default in EFFECTOR_CHANNELS:
            if ctype == 's':
                ac.NewChannel(name, lx.symbol.sTYPE_STRING)
            elif ctype == 'b':
                ac.NewChannel(name, lx.symbol.sTYPE_BOOLEAN)
                ac.SetDefault(0.0, int(default))
            elif ctype == 'i':
                ac.NewChannel(name, lx.symbol.sTYPE_INTEGER)
                ac.SetDefault(0.0, int(default))
                if name in CHANNEL_HINTS:
                    ac.SetHint(CHANNEL_HINTS[name])
            elif ctype == 'p':
                ac.NewChannel(name, lx.symbol.sTYPE_PERCENT)
                ac.SetDefault(float(default), 0)
            elif ctype == 'f':
                ac.NewChannel(name, lx.symbol.sTYPE_FLOAT)
                ac.SetDefault(float(default), 0)
            elif ctype == 'd':
                ac.NewChannel(name, lx.symbol.sTYPE_DISTANCE)
                ac.SetDefault(float(default), 0)

    def pkg_TestInterface(self, guid):
        return lx.service.GUID().Compare(
            guid, lx.symbol.u_PACKAGEINSTANCE) == 0

    def pkg_Attach(self):
        return TypeOpEffectorInstance()


class TypeOpModifiersConnection(lxifc.SchematicConnection):
    """Ordered stack input 'Text Modifiers' on the Rich Text node —
    accepts only typeop.effector items."""

    def __init__(self):
        self.scn_svc = lx.service.Scene()

    def schm_ItemFlags(self, item):
        item = lx.object.Item(item)
        if item.Type() == self.scn_svc.ItemTypeLookup(SERVER):
            return lx.symbol.fSCON_ORDERED
        return 0

    def schm_AllowConnect(self, item_from, item_to):
        try:
            eff_type = self.scn_svc.ItemTypeLookup(EFFECTOR_SERVER)
        except Exception:
            return False
        return bool(lx.object.Item(item_from).TestType(eff_type))

    def schm_GraphName(self):
        return MODIFIERS_GRAPH




class TypeOpModFalloffConnection(lxifc.SchematicConnection):
    """Falloff input PER Text Modifier (V4 step 2) — hangs on the
    typeop.effector item, accepts only falloffs."""

    def __init__(self):
        self.scn_svc = lx.service.Scene()

    def schm_ItemFlags(self, item):
        item = lx.object.Item(item)
        try:
            if item.Type() == self.scn_svc.ItemTypeLookup(EFFECTOR_SERVER):
                return lx.symbol.fSCON_ORDERED
        except Exception:
            pass
        return 0

    def schm_AllowConnect(self, item_from, item_to):
        falloff_type = self.scn_svc.ItemTypeLookup(lx.symbol.sITYPE_FALLOFF)
        return bool(lx.object.Item(item_from).TestType(falloff_type))

    def schm_GraphName(self):
        return MOD_FALLOFF_GRAPH


class CmdAddModifier(lxu.command.BasicCommand):
    """typeop.addModifier — one click: create a modifier, connect it to the
    selected Rich Text item, leave it selected (Properties
    open right away)."""

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        target = _selected_typeop()
        if target is None:
            _log('addModifier: no TypeOp item selected')
            return
        try:
            lx.eval('item.create %s' % EFFECTOR_SERVER)
            mod_ident = None
            for it in lxu.select.ItemSelection().current():
                it = lx.object.Item(it)
                if lx.service.Scene().ItemTypeName(it.Type()) \
                        == EFFECTOR_SERVER:
                    mod_ident = it.Ident()
            if mod_ident is None:
                _log('addModifier: item creation failed - '
                     'item type may lack a supertype!')
                return
            lx.eval('item.name "Text Modifier" item')
            # turn off locator drawing in the viewport: the item is
            # pure data. Both channel writes guarded — the
            # channel tokens vary between versions.
            try:
                lx.eval('!item.channel locator$size 0.0')
            except Exception:
                pass
            try:
                lx.eval('!item.channel locator$drawShape custom')
                lx.eval('!item.channel locator$isShape none')
            except Exception:
                pass
            lx.eval('item.link %s {%s} {%s}'
                    % (MODIFIERS_GRAPH, mod_ident, target.Ident()))
            _log('Text Modifier created and connected: %s' % mod_ident)
        except Exception:
            _log('addModifier failed:\n%s' % traceback.format_exc())


# ===========================================================================
# bless — tags as a dict, without try/except (verified pattern)
# ===========================================================================

FALLOFF_GRAPH = 'typeop.falloff'
CURVE_GRAPH = 'typeop.curve'


class TypeOpCurveConnection(lxifc.SchematicConnection):
    """Schematic input 'Curve Input' — accepts mesh items (curve content
    is checked at eval time).
    """

    def __init__(self):
        self.scn_svc = lx.service.Scene()

    def schm_ItemFlags(self, item):
        item = lx.object.Item(item)
        if item.Type() == self.scn_svc.ItemTypeLookup(SERVER):
            return lx.symbol.fSCON_ORDERED
        return 0

    def schm_AllowConnect(self, item_from, item_to):
        mesh_type = self.scn_svc.ItemTypeLookup(lx.symbol.sITYPE_MESH)
        return bool(lx.object.Item(item_from).TestType(mesh_type))

    def schm_GraphName(self):
        return CURVE_GRAPH



class TypeOpFalloffConnection(lxifc.SchematicConnection):
    """Makes the graph 'typeop.falloff' visible in the Schematic (pyMop pattern):
    schm_ItemFlags attaches the input to our items, schm_AllowConnect
    only admits falloff items (green/red link)."""

    def __init__(self):
        self.scn_svc = lx.service.Scene()

    def schm_ItemFlags(self, item):
        item = lx.object.Item(item)
        if item.Type() == self.scn_svc.ItemTypeLookup(SERVER):
            return lx.symbol.fSCON_ORDERED
        return 0

    def schm_AllowConnect(self, item_from, item_to):
        falloff_type = self.scn_svc.ItemTypeLookup(lx.symbol.sITYPE_FALLOFF)
        return bool(lx.object.Item(item_from).TestType(falloff_type))

    def schm_GraphName(self):
        return FALLOFF_GRAPH




lx.bless(TypeOpPackage, SERVER, {
    lx.symbol.sPKG_SUPERTYPE: lx.symbol.sITYPE_MESHOP,
    lx.symbol.sSRV_USERNAME: USERNAME,
    lx.symbol.sPKG_GRAPHS: '%s;%s;%s' % (FALLOFF_GRAPH, CURVE_GRAPH,
                                         MODIFIERS_GRAPH),
    # generator meshop (Foundry CreateVertex pattern): needs no selection,
    # no mesh transform dependency. Without SELECTIONTYPES the
    # add-operator browser cannot categorize the op.
    getattr(lx.symbol, 'sPMODEL_SELECTIONTYPES', 'pmodel.selectionTypes'): '-',
    getattr(lx.symbol, 'sPMODEL_NOTRANSFORM', 'pmodel.noTransform'): '.',
})

lx.bless(TypeOpEffectorPackage, EFFECTOR_SERVER, {
    lx.symbol.sSRV_USERNAME: 'Text Modifier',
    lx.symbol.sPKG_GRAPHS: MOD_FALLOFF_GRAPH,
    # WITHOUT a supertype the package registers no
    # creatable item type ("Unknown item type"). Locator = plan B from
    # the design — the item appears in list/schematic, item.create works.
    lx.symbol.sPKG_SUPERTYPE: lx.symbol.sITYPE_LOCATOR,
})

lx.bless(TypeOpModFalloffConnection, MOD_FALLOFF_GRAPH, {
    lx.symbol.sSRV_USERNAME: 'Falloff',
})

lx.bless(TypeOpModifiersConnection, MODIFIERS_GRAPH, {
    lx.symbol.sSRV_USERNAME: 'Text Modifiers',
})

lx.bless(TypeOpCurveConnection, CURVE_GRAPH, {
    lx.symbol.sSRV_USERNAME: 'Curve Input',
})

lx.bless(TypeOpFalloffConnection, FALLOFF_GRAPH, {
    lx.symbol.sSRV_USERNAME: 'Falloff Input',
})

lx.bless(TypeOpEvalModifier, SERVER + '.mod', {
    lx.symbol.sMOD_TYPELIST: SERVER,
    lx.symbol.sMOD_GRAPHLIST: '%s %s %s %s' % (
        FALLOFF_GRAPH, CURVE_GRAPH, MODIFIERS_GRAPH,
        MOD_FALLOFF_GRAPH),
})



lx.bless(CmdNewRichText, 'typeop.newRichText')
lx.bless(CmdBrowse, 'typeop.browse')

class CmdBakeGlyphs(lxu.command.BasicCommand):
    """typeop.bakeGlyphs — one mesh item per unique character, grouped, with the
    replicator wired up. Every command here comes from a live Modo history."""

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        target = _selected_typeop()
        if target is None:
            _log('bakeGlyphs: select the TypeOp item first')
            return
        try:
            self._bake(target)
        except Exception:
            _log('bakeGlyphs failed:\n%s' % traceback.format_exc())

    @staticmethod
    def _chan(name, default='', ident=None):
        """item:{ident} — independent of the selection. The selection dance was
        what raised "Command unavailable" and its modal dialog (the freeze)."""
        try:
            if ident:
                return lx.eval('item.channel {%s$%s} ? item:{%s}'
                               % (SERVER, name, ident))
            return lx.eval('item.channel {%s$%s} ?' % (SERVER, name))
        except Exception:
            return default

    @staticmethod
    def _set_chan(name, value, ident):
        try:
            lx.eval('item.channel {%s$%s} {%s} item:{%s}'
                    % (SERVER, name, value, ident))
            return True
        except Exception:
            return False

    @staticmethod
    def _selected_ident():
        for it in lxu.select.ItemSelection().current():
            return lx.object.Item(it).Ident()
        return None

    @staticmethod
    def _mesh_of_op(op_item):
        """The MESH the op hangs on. A meshop is not a CHILD of the mesh — it
        sits in its operation stack, the `deformers` graph
        (link.delete {deformers:mesh002:-1:typeop.TypeOp027:82}). Both link
        directions are tried: the graph is walked forward AND backward, the way
        SchematicNerd does it, because guessing the direction is exactly the
        kind of assumption that has cost a round every time."""
        try:
            scene = lxu.select.SceneSelection().current()
            graph = lx.object.ItemGraph(scene.GraphLookup('deformers'))
            svc = lx.service.Scene()
            for walk in ('rev', 'fwd'):
                n = (graph.RevCount(op_item) if walk == 'rev'
                     else graph.FwdCount(op_item))
                for i in range(n):
                    it = lx.object.Item(
                        graph.RevByIndex(op_item, i) if walk == 'rev'
                        else graph.FwdByIndex(op_item, i))
                    if svc.ItemTypeName(it.Type()) == lx.symbol.sITYPE_MESH:
                        return it.Ident()
        except Exception:
            _log('bakeGlyphs: deformers lookup failed:\n%s'
                 % traceback.format_exc())
        for it in lxu.select.ItemSelection().current():   # last resort
            i2 = lx.object.Item(it)
            try:
                if lx.service.Scene().ItemTypeName(
                        i2.Type()) == lx.symbol.sITYPE_MESH:
                    return i2.Ident()
            except Exception:
                pass
        return None

    def _bake(self, target):
        source_op = target.Ident()
        source = self._mesh_of_op(target)
        if not source:
            _log('bakeGlyphs: could not find the mesh behind the op')
            return

        text = self._chan('text', '', source_op)
        chars = sorted({c for c in text if not c.isspace()})
        if not chars:
            _log('bakeGlyphs: no characters to bake')
            return

        mode_now = self._chan('outputMode', 'solid', source_op)
        carry = [(n, self._chan(n, '', source_op)) for n in
                 ('size', 'depth', 'capMode', 'gridDensity', 'forceQuads',
                  'rimLoops', 'smoothing', 'subdivide', 'resolution',
                  'fontPath', 'bevel', 'bevelWidth')]

        made = []
        for ch in chars:
            lx.eval('typeop.newRichText')
            new_op = None
            for it in lxu.select.ItemSelection().current():
                i2 = lx.object.Item(it)
                try:
                    if lx.service.Scene().ItemTypeName(i2.Type()) == SERVER:
                        new_op = i2.Ident()
                        break
                except Exception:
                    pass
            if new_op is None:
                t = _selected_typeop()
                new_op = t.Ident() if t is not None else None
            if new_op is None:
                _log('bakeGlyphs: the new op could not be identified')
                return
            scratch_mesh = self._mesh_of_op(lx.object.Item(
                lxu.select.ItemSelection().current()[0])) \
                if lxu.select.ItemSelection().current() else None

            for name, val in carry:
                if val not in ('', None):
                    self._set_chan(name, val, new_op)
            if mode_now in ('points', 'curves'):
                self._set_chan('outputMode', 'solid', new_op)
            self._set_chan('text', ch, new_op)

            lx.eval('select.type polygon')
            lx.eval('select.all')
            lx.eval('select.copy')
            lx.eval('layer.new')
            lx.eval('select.paste')
            lx.eval('select.type item')
            proto = self._selected_ident()
            name = 'TypeOp_%s' % (ch if ch.isalnum() else ord(ch))
            lx.eval('item.name {%s}' % name)
            try:
                lx.eval('center.bbox center')
            except Exception:
                pass
            if proto:
                made.append(proto)

        if not made:
            return

        lx.eval('select.drop item')
        for ident in made:
            lx.eval('select.item {%s} add' % ident)
        lx.eval('group.create Prototypes mode:selItems')
        group = self._selected_ident()

        if group:                       # position in the group IS the index
            for pos, ident in enumerate(made):
                try:
                    lx.eval('group.itemPos {%s} {%s} %d' % (ident, group, pos))
                except Exception:
                    pass

        if not self._set_chan('outputMode', 'points', source_op):
            _log('bakeGlyphs: could not switch the op to points')

        if group:
            try:
                lx.eval('item.create replicator')
                rep = self._selected_ident()
                if rep:
                    # mesh -> replicator; item.link is selection-independent,
                    # replicator.particle acts on the SELECTION and silently
                    # connected nothing.
                    lx.eval('item.link particle.source {%s} {%s} '
                            'posT:0 replace:false' % (source, rep))
                    lx.eval('replicator.source {%s}' % group)
            except Exception:
                _log('bakeGlyphs: replicator not wired:\n%s'
                     % traceback.format_exc())
        _log('bakeGlyphs: %d prototypes (%s); op on points; item map '
             'TypeOp_Index' % (len(made), ' '.join(chars)))


lx.bless(CmdReload, 'typeop.reload')
lx.bless(CmdFonts, 'typeop.fonts')
lx.bless(CmdSetFont, 'typeop.setFont')
lx.bless(CmdAddModifier, 'typeop.addModifier')
lx.bless(CmdPresetTypeOn, 'typeop.presetTypeOn')
lx.bless(CmdPresetWave, 'typeop.presetWave')
lx.bless(CmdBakeGlyphs, 'typeop.bakeGlyphs')

_log('Server registered (%s), engine: %s'
     % (SERVER, 'OK' if _ENGINE_OK else 'FAILED - see above'))
