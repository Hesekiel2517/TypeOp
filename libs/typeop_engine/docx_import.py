# -*- coding: utf-8 -*-
"""docx_import.py — Word documents as a text source. Deliberately
WITHOUT python-docx: .docx is zip + XML, and the subset we need
(paragraphs, runs with formatting, alignment) is small.
"""

import json
import zipfile
import xml.etree.ElementTree as ET

_W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def _run_props(rpr):
    bold = italic = False
    size = None
    family = ''
    if rpr is not None:
        b = rpr.find(_W + 'b')
        if b is not None and b.get(_W + 'val', '1') not in ('0', 'false'):
            bold = True
        i = rpr.find(_W + 'i')
        if i is not None and i.get(_W + 'val', '1') not in ('0', 'false'):
            italic = True
        sz = rpr.find(_W + 'sz')
        if sz is not None:
            try:
                size = float(sz.get(_W + 'val')) / 2.0   # half-points
            except (TypeError, ValueError):
                size = None
        fonts = rpr.find(_W + 'rFonts')
        if fonts is not None:
            family = fonts.get(_W + 'ascii') \
                or fonts.get(_W + 'hAnsi') or ''
    return bold, italic, size, family


def load_docx(path):
    """.docx → TypeOp-JSON-String (version 1)."""
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read('word/document.xml'))
    body = root.find(_W + 'body')
    paras = []
    sizes = {}
    for p in (body.findall(_W + 'p') if body is not None else []):
        align = 'left'
        ppr = p.find(_W + 'pPr')
        if ppr is not None:
            jc = ppr.find(_W + 'jc')
            if jc is not None:
                align = {'center': 'center', 'right': 'right', 'end':
                         'right', 'both': 'justify',
                         'distribute': 'justify'}.get(
                    jc.get(_W + 'val', ''), 'left')
        runs = []
        for r in p.findall(_W + 'r'):
            text = ''.join(t.text or '' for t in r.findall(_W + 't'))
            for _br in r.findall(_W + 'br'):
                text += '\n'
            if not text:
                continue
            bold, italic, size, family = _run_props(r.find(_W + 'rPr'))
            if size:
                sizes[size] = sizes.get(size, 0) + len(text)
            runs.append({'text': text, 'bold': bold, 'italic': italic,
                         'size': size, 'family': family})
        paras.append({'align': align, 'runs': runs})

    base = max(sizes, key=sizes.get) if sizes else 12.0
    out = {'version': 1, 'blocks': []}
    for para in paras:
        block = {'type': 'paragraph', 'runs': []}
        if para['align'] != 'left':
            block['align'] = para['align']
        for r in para['runs']:
            run = {'text': r['text']}
            name = (r['family'] or '').strip()
            if r['bold'] and r['italic']:
                name = ('%s Bold Italic' % name).strip()
            elif r['bold']:
                name = ('%s Bold' % name).strip()
            elif r['italic']:
                name = ('%s Italic' % name).strip()
            if name:
                run['font'] = name
            if r['size'] and abs(r['size'] - base) > 0.01:
                run['sizeFactor'] = round(r['size'] / base, 4)
            block['runs'].append(run)
        if block['runs']:
            out['blocks'].append(block)
    return json.dumps(out, ensure_ascii=False)
