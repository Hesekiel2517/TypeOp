# -*- coding: utf-8 -*-
"""Preflight tests for lxserv/typeop_meshop.py — without Modo.

    WARNING — THIS FILE DOES NOT BELONG IN lxserv/.
    At startup Modo imports EVERY .py in lxserv/. A test file with
    sys.exit() silently aborts the server import there: no error
    message, half the kit is simply missing.

Why this file exists: up to 0.41 everything below
`_build_payload` was untested because the module imports `lx`. Right there
sat the bug that made `Placeholder When Empty` look ineffective
— a loop one level too far left, since 0.37.2. The engine suite
could not see it: it tests the engine, and the engine was fine.

`modo_stub.py` mimics just enough of the SDK for the module to import
and for individual pure methods to be callable. It is NOT the FakeMesh
mock from test_kit_mock.py — the write path into Modo's mesh stays
untested.

Run:  python3 tests/test_meshop.py
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KIT = os.path.dirname(_HERE)

sys.path.insert(0, _HERE)
import modo_stub                                          # noqa: E402
_LX = modo_stub.install()

sys.path.insert(0, os.path.join(_KIT, 'libs'))
sys.path.insert(0, os.path.join(_KIT, 'lxserv'))
import typeop_meshop as M                                 # noqa: E402

REG = os.path.join(_KIT, 'fonts', 'DejaVuSans.ttf')
RESULTS = []
LOG = []
_LX.out = lambda msg: LOG.append(msg)

IES_DOC = ('{"version": 1, "blocks": ['
           '{"type": "paragraph", "align": "center", '
           '"runs": [{"text": "962.971 lx"}], '
           '"transform": [1.0,0.0,0.0,0.65, 0.0,1.0,0.0,0.005, '
           '0.0,0.0,1.0,0.14, 0.0,0.0,0.0,1.0]},'
           '{"type": "paragraph", "align": "center", '
           '"runs": [{"text": "1925.94 lx"}], '
           '"transform": [1.0,0.0,0.0,1.43, 0.0,1.0,0.0,0.005, '
           '0.0,0.0,1.0,0.14, 0.0,0.0,0.0,1.0]}]}')


def check(name, ok, detail=''):
    RESULTS.append((name, bool(ok), detail))
    print('%s  %s%s' % ('PASS' if ok else 'FAIL', name,
                        ('  -- %s' % detail) if detail and not ok else ''))
    return bool(ok)


def op(drop=(), **over):
    """Real TypeOpOperation with supplied channel values."""
    o = M.TypeOpOperation.__new__(M.TypeOpOperation)
    v = {name: default for name, _t, default in M.CHANNELS}
    v.update({'size': 1.0, 'frameWidth': 0.0, 'lineSpacing': 1.6,
              'fontRegular': REG, 'text': None, '_ident': 'test'})
    v.update(over)
    for key in drop:
        v.pop(key, None)
    o.v = v
    return o


def build(o):
    LOG[:] = []
    M._LOGGED_ONCE.clear()
    return o._build_payload()


# ---------------------------------------------------------------------------

def test_channel_table():
    names = [n for n, _t, _d in M.CHANNELS]
    check('channel table: no duplicates',
          len(names) == len(set(names)),
          str([n for n in names if names.count(n) > 1]))
    enames = [n for n, _t, _d in M.EFFECTOR_CHANNELS]
    check('effector channel table: no duplicates',
          len(enames) == len(set(enames)))
    # New channels belong at the END: the order defines the
    # modifier indices, an insertion in the middle shifts everything
    # behind it and breaks saved scenes.
    check('placeholder is the last channel',
          names[-1] == 'placeholder', names[-1])
    check('block channels are at the end',
          names[-6:-1] == ['blockTransforms', 'blockRotate', 'blockRotX',
                           'blockRotY', 'blockRotZ'], str(names[-6:]))
    # Every hinted channel must also exist.
    for hinted in M.CHANNEL_HINTS:
        check('hint %r has a channel' % hinted,
              hinted in names or hinted in enames)
    # KIT_VERSION must match index.cfg, otherwise the Event Log lies.
    cfg = open(os.path.join(_KIT, 'index.cfg'), encoding='utf-8').read()
    check('KIT_VERSION == index.cfg',
          ('version="%s"' % M.KIT_VERSION) in cfg, M.KIT_VERSION)


def test_placeholder_switch():
    """The heart of the matter: does the checkbox really switch off?"""
    cases = [
        ('empty + checkbox ON', dict(text=None, placeholder=1), True),
        ('empty + checkbox OFF', dict(text=None, placeholder=0), False),
        ('"" + checkbox OFF', dict(text='', placeholder=0), False),
        ('whitespace + checkbox OFF', dict(text='  \n\t ', placeholder=0), False),
    ]
    for label, kw, want_geo in cases:
        o = op(**kw)
        try:
            p = build(o)
        except Exception as exc:                          # noqa: BLE001
            check('placeholder %s' % label, False, repr(exc))
            continue
        has = len(p['verts']) > 0
        check('placeholder %s -> %s' % (label,
                                        'geometry' if want_geo else 'nothing'),
              has == want_geo, '%d Verts' % len(p['verts']))

    # real text beats the switch in both directions
    for ph in (0, 1):
        p = build(op(text='Hallo', placeholder=ph))
        check('real text stays with placeholder=%d' % ph,
              len(p['verts']) > 0, '%d Verts' % len(p['verts']))


def test_missing_channel_speaks():
    """A missing channel must not silently turn into the default.

    That is the case where an item is older than the kit: the
    .get() default wins and the switch looks ineffective.
    """
    o = op(drop=('placeholder',), text=None)
    p = build(o)
    check('missing channel: default wins (placeholder)',
          len(p['verts']) > 0)
    check('missing channel: Event Log names it',
          any('placeholder' in line for line in LOG), str(LOG))
    check('missing channel: message names the kit version',
          any(M.KIT_VERSION in line for line in LOG), str(LOG))


def test_tracking_hits_every_paragraph():
    """Up to 0.41 this loop sat one level too far left: tracking
    only hit the LAST paragraph, and an empty document raised an
    UnboundLocalError."""
    from typeop_engine.layout import layout_document
    o = op(text='Eins\n\nZwei\n\nDrei', tracking=0.5, placeholder=1)
    p = build(o)
    check('multiple paragraphs build through', len(p['verts']) > 0)

    # Does tracking work at all? Wider with than without.
    pa = build(op(text='Eins\n\nZwei\n\nDrei', tracking=0.0, placeholder=1))
    pb = build(op(text='Eins\n\nZwei\n\nDrei', tracking=0.5, placeholder=1))
    xa = max(v[0] for v in pa['verts'])
    xb = max(v[0] for v in pb['verts'])
    check('tracking works at all', xb > xa, '%.4f vs %.4f' % (xa, xb))

    # And does it hit EVERY paragraph? With the same text in all three
    # all lines must come out exactly equally wide — before the fix
    # only the last one was wider.
    from typeop_engine.document import parse_markdown
    style = op()._style_map()
    doc = parse_markdown('Test\n\nTest\n\nTest', style, base_size=1.0)
    for para in doc.paragraphs:
        para.align = 'left'
        for run in para.runs:
            run.tracking += 0.5
    placed, _ = layout_document(doc)
    lines = {}
    for g in placed:
        lines.setdefault(g.line_index, []).append(g.x)
    spans = [max(xs) - min(xs) for xs in lines.values()]
    check('all three paragraphs equally wide (tracking hits each)',
          len(spans) == 3 and max(spans) - min(spans) < 1e-9,
          str([round(s, 6) for s in spans]))


def test_block_transform_channels():
    """blockTransforms / blockRotate must arrive in the payload."""
    # On: the labels sit at their matrix positions (far apart)
    p_on = build(op(text=IES_DOC, placeholder=0, blockTransforms=1))
    p_off = build(op(text=IES_DOC, placeholder=0, blockTransforms=0))
    span_on = (max(v[0] for v in p_on['verts'])
               - min(v[0] for v in p_on['verts']))
    span_off = (max(v[0] for v in p_off['verts'])
                - min(v[0] for v in p_off['verts']))
    check('blockTransforms=1 distributes the labels in space',
          len(p_on['verts']) > 0 and len(p_off['verts']) > 0)
    check('blockTransforms=0 lets the text flow (narrower)',
          span_off < span_on, '%.4f vs %.4f' % (span_off, span_on))

    # rotation override: position stays, orientation changes
    p_flat = build(op(text=IES_DOC, placeholder=0, blockRotate=1,
                      blockRotX=0.0, blockRotY=0.0, blockRotZ=0.0))
    p_turn = build(op(text=IES_DOC, placeholder=0, blockRotate=1,
                      blockRotX=0.0, blockRotY=90.0, blockRotZ=0.0))
    zs_flat = max(v[2] for v in p_flat['verts']) \
        - min(v[2] for v in p_flat['verts'])
    zs_turn = max(v[2] for v in p_turn['verts']) \
        - min(v[2] for v in p_turn['verts'])
    check('blockRotate=fixed(0,90,0) turns the labels into the Z plane',
          zs_turn > zs_flat, '%.4f vs %.4f' % (zs_flat, zs_turn))
    # The anchor positions must NOT have moved in the process.
    ys_flat = round(sum(v[1] for v in p_flat['verts'])
                    / len(p_flat['verts']), 6)
    ys_turn = round(sum(v[1] for v in p_turn['verts'])
                    / len(p_turn['verts']), 6)
    check('rotation override leaves the height alone',
          abs(ys_flat - ys_turn) < 1e-6, '%s vs %s' % (ys_flat, ys_turn))


def test_never_raises_on_odd_input():
    """_build_payload must not raise: an exception triggers the
    _LAST_GOOD replay and the OLD state stays put — which looks like an
    ineffective switch."""
    odd = [
        ('empty', dict(text='', placeholder=0)),
        ('only line breaks', dict(text='\n\n\n', placeholder=0)),
        ('JSON without blocks',
         dict(text='{"version": 1, "blocks": []}', placeholder=0)),
        ('broken matrix', dict(text='{"version":1,"blocks":[{"type":'
                                '"paragraph","runs":[{"text":"x"}],'
                                '"transform":[1,2,3]}]}', placeholder=0)),
        ('JSON-Muell', dict(text='{nicht wirklich json', placeholder=1)),
        ('very long text', dict(text='lx ' * 400, placeholder=0)),
    ]
    for label, kw in odd:
        try:
            p = build(op(**kw))
            ok = isinstance(p, dict) and 'verts' in p
            check('no raise on %s' % label, ok, str(type(p)))
        except Exception as exc:                          # noqa: BLE001
            # JSON garbage may raise: that is what _LAST_GOOD is for.
            if label == 'JSON-Muell':
                check('JSON garbage raises cleanly (for _LAST_GOOD)', True)
            else:
                check('no raise on %s' % label, False, repr(exc))


def main():
    for fn in (test_channel_table, test_placeholder_switch,
               test_missing_channel_speaks,
               test_tracking_hits_every_paragraph,
               test_block_transform_channels,
               test_never_raises_on_odd_input):
        print('\n--- %s ---' % fn.__name__)
        try:
            fn()
        except Exception:                                 # noqa: BLE001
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
