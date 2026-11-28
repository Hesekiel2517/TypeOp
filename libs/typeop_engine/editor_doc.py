# -*- coding: utf-8 -*-
"""editor_doc.py — bridge between editor runs and TypeOp JSON (pure
Python). The Qt editor extracts (family, bold, italic, size,
material) per text fragment; this module maps it to the document
schema and resolves style names.
"""

import json


def font_name(family, bold, italic):
    """Family + style flags → font index name with style suffix."""
    name = (family or '').strip()
    if bold and italic:
        return ('%s Bold Italic' % name).strip()
    if bold:
        return ('%s Bold' % name).strip()
    if italic:
        return ('%s Italic' % name).strip()
    return name


def blocks_to_json(blocks, aligns=None, spacings=None):
    """[[{text, font_name?, family, bold, italic, size_factor,
    material}, ...], ...] (one list per paragraph) → TypeOp JSON string.
    aligns: optional list of 'left/center/right/justify' per paragraph."""
    out = {'version': 1, 'blocks': []}
    for bi, runs in enumerate(blocks):
        para = {'type': 'paragraph', 'runs': []}
        if aligns and bi < len(aligns) and aligns[bi] != 'left':
            para['align'] = aligns[bi]
        if spacings and bi < len(spacings):
            ls, sa = spacings[bi]
            if abs(ls - 1.6) > 1e-3:
                para['lineSpacing'] = round(ls, 3)
            if abs(sa - 0.6) > 1e-3:
                para['spaceAfter'] = round(sa, 3)
        for r in runs:
            text = r.get('text', '')
            if not text:
                continue
            run = {'text': text}
            name = (r.get('font_name') or '').strip() \
                or font_name(r.get('family', ''), r.get('bold'),
                             r.get('italic'))
            if name:
                run['font'] = name
            sf = float(r.get('size_factor', 1.0) or 1.0)
            if abs(sf - 1.0) > 1e-4:
                run['sizeFactor'] = round(sf, 4)
            mat = (r.get('material') or '').strip()
            if mat and mat != 'Default':
                run['material'] = mat
            para['runs'].append(run)
        if para['runs']:
            out['blocks'].append(para)
    return json.dumps(out, ensure_ascii=False)


def resolve_style_candidates(name):
    """Resolution chain for font names: exact first, then style suffixes
    shortened step by step: 'X Bold Italic' -> 'X Bold' -> 'X Italic'
    -> 'X'.
    """
    name = (name or '').strip()
    if not name:
        return []
    cands = [name]
    low = name.lower()
    # Italic/Oblique are synonyms (DejaVu calls its italic "Oblique" —
    # without this bridge italic silently fell back to the family).
    if 'italic' in low:
        cands.append(name.replace('Italic', 'Oblique')
                         .replace('italic', 'Oblique'))
    elif 'oblique' in low:
        cands.append(name.replace('Oblique', 'Italic')
                         .replace('oblique', 'Italic'))
    for suffix in (' bold italic', ' bold oblique', ' italic', ' oblique',
                   ' bold'):
        if low.endswith(suffix):
            base = name[: -len(suffix)].strip()
            if 'bold' in suffix and ('italic' in suffix
                                     or 'oblique' in suffix):
                cands.extend(['%s Bold' % base, '%s Italic' % base,
                              '%s Oblique' % base])
            cands.append(base)
            break
    seen = set()
    return [c for c in cands if not (c in seen or seen.add(c))]
