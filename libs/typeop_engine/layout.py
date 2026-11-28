# -*- coding: utf-8 -*-
"""layout.py — line breaking, alignment, placement. Turns a Document
into a flat list of PlacedGlyphs with absolute positions and
fragment metadata (char/word/line indices).
"""

from .shaping import FontFace


class PlacedGlyph(object):
    __slots__ = ('glyph', 'font', 'x', 'y', 'scale', 'char', 'material',
                 'char_index', 'word_index', 'line_index', 'run', 'para')

    def __init__(self, glyph, font, x, y, scale, char, material,
                 char_index, word_index, line_index, run, para=None):
        self.glyph = glyph          # glyph name
        self.font = font            # FontFace
        self.x = x                  # origin (baseline position)
        self.y = y
        self.scale = scale          # font units → scene units
        self.char = char
        self.material = material
        self.char_index = char_index
        self.word_index = word_index
        self.line_index = line_index
        self.run = run
        self.para = para            # Paragraph — carries .transform, among others


def block_transform(placed):
    """Block matrix of a placed glyph, or None.

    One place for access, so that layout, tessellation and meshop
    answer the same question the same way — also for PlacedGlyphs built
    without a paragraph reference (tests, third-party code).
    """
    para = getattr(placed, 'para', None)
    if para is None:
        return None
    return getattr(para, 'transform', None)


class _Cluster(object):
    """One character with prepared metrics, not yet positioned.
    """
    __slots__ = ('char', 'run', 'face', 'glyph', 'scale', 'advance')

    def __init__(self, char, run):
        self.char = char
        self.run = run
        self.face = FontFace.get(run.font)
        self.glyph = self.face.glyph_name(char)
        self.scale = run.size / float(self.face.cap_height)
        self.advance = self.face.advance(self.glyph) * self.scale \
            + run.tracking * run.size


def _measure(clusters):
    """Width of a cluster sequence incl. kerning within the same runs."""
    width = 0.0
    prev = None
    for c in clusters:
        if prev is not None and prev.run is c.run:
            width += prev.face.kern(prev.glyph, c.glyph) * prev.scale
        width += c.advance
        prev = c
    return width






def _apply_ligatures(clusters):
    """Greedy ligature substitution within a word: the longest GSUB liga
    sequence wins; only within the same run (same font/size). The
    ligature becomes ONE cluster (= one char_index) — selectors and
    maps count it as one character.
    """
    out = []
    i = 0
    n = len(clusters)
    while i < n:
        c = clusters[i]
        firsts = c.face.liga_firsts()
        if c.glyph not in firsts:
            out.append(c)
            i += 1
            continue
        matched = False
        for key, lig in c.face.liga_map():
            k = len(key)
            if i + k > n:
                continue
            seq = clusters[i:i + k]
            if any(s.run is not c.run for s in seq[1:]):
                continue
            if tuple(s.glyph for s in seq) != key:
                continue
            merged = _Cluster(c.char, c.run)
            merged.char = ''.join(s.char for s in seq)
            merged.glyph = lig
            merged.advance = c.face.advance(lig) * c.scale \
                + c.run.tracking * c.run.size
            out.append(merged)
            i += k
            matched = True
            break
        if not matched:
            out.append(c)
            i += 1
    return out


def _flow_frames(placed, frame_height, adv):
    """Text flow across frames: lines whose baseline slips below the
    frame height move to the next frame (offset adv per frame, y
    restarts at the top).

    Transformed paragraphs stand outside the flow and are
    skipped here: their local baseline starts at y = 0, so a
    multi-line label would otherwise be sorted into the next frame
    from its second line on and torn apart.
    """
    if frame_height <= 0.0 or not placed:
        return
    flow = [p for p in placed if block_transform(p) is None]
    if not flow:
        return
    line_y = {}
    for p in flow:
        line_y.setdefault(p.line_index, p.y)
    frame_of = {li: int((-y) // frame_height) if y < 0 else 0
                for li, y in line_y.items()}
    ax, ay = adv
    for p in flow:
        fi = frame_of[p.line_index]
        if fi > 0:
            p.x += fi * ax
            p.y += fi * frame_height + fi * ay


def _hyphenator(lang):
    """pyphen instance or None (missing language/lib -> silently off)."""
    if not lang:
        return None
    try:
        import pyphen
        try:
            return pyphen.Pyphen(lang=lang)
        except KeyError:
            return pyphen.Pyphen(lang='de_DE')
    except Exception:
        return None


def _try_hyphen(clusters, hyph, avail):
    """Largest hyphenation point whose head + '-' fits into avail.
    Returns (head_clusters_with_hyphen, tail_clusters) or None."""
    word = ''.join(c.char for c in clusters)
    try:
        positions = sorted(hyph.positions(word), reverse=True)
    except Exception:
        return None
    for pos in positions:
        if pos < 2 or len(word) - pos < 2:
            continue
        head = clusters[:pos]
        dash = _Cluster('-', head[-1].run)
        head_w = _measure(head) + dash.advance
        if head_w <= avail:
            return head + [dash], clusters[pos:]
    return None


def layout_document(doc):
    """Document → (PlacedGlyphs, Stats)."""
    placed = []
    y = 0.0
    char_index = 0
    word_index = 0
    line_index = 0

    first_line = True
    for para in doc.paragraphs:
        # A paragraph WITH a matrix stands outside the text flow: it is
        # set locally at the origin (baseline of the FIRST line = y 0) and
        # does not advance the flow pointer. Paragraphs without a matrix stack
        # exactly as before; mixed documents are allowed.
        tf = getattr(para, 'transform', None)
        # 1) character stream across all runs, split into words at spaces.
        words = []          # list of cluster lists
        spaces = []         # space clusters between the words
        current = []
        for run in para.runs:
            for ch in run.text:
                if ch == ' ':
                    if current:
                        words.append(current)
                        current = []
                    spaces.append(_Cluster(' ', run))
                else:
                    current.append(_Cluster(ch, run))
                    # keep the space list in sync (max. 1 per gap)
                    if len(spaces) < len(words):
                        spaces.append(None)
        if current:
            words.append(current)
        while len(spaces) < max(len(words) - 1, 0):
            spaces.append(None)

        if not words:
            if tf is not None:
                continue            # empty label: no glyph, no advance
            if not first_line:
                y -= para.line_spacing * max(
                    [r.size for r in para.runs]
                    or [doc.defaults.get('size', 1.0)])
            first_line = False
            continue

        if tf is not None:
            flow_y, flow_first = y, first_line
            y = 0.0
            first_line = True

        # 2) greedy wrap at the frame width — with optional
        #    hyphenation (pyphen): when a word no longer fits, the
        #    largest hyphenation point is searched whose head + '-' still
        #    line fits; the remainder continues (without a word
        #    boundary marker) into the next line.
        if getattr(doc, 'ligatures', False):
            words = [_apply_ligatures(w) for w in words]
        items = [{'clusters': words[0], 'space': None, 'cont': False}]
        for i in range(1, len(words)):
            items.append({'clusters': words[i], 'space': spaces[i - 1],
                          'cont': False})

        hyph = _hyphenator(doc.hyphenate)
        lines = []
        line = []
        width = 0.0
        k = 0
        while k < len(items):
            item = items[k]
            sp_w = item['space'].advance if (line and item['space']) else 0.0
            w = _measure(item['clusters'])
            if doc.frame_width <= 0 or width + sp_w + w <= doc.frame_width:
                line.append(item)
                width += sp_w + w
                k += 1
                continue
            # does not fit: try hyphenating (also on an empty line —
            # otherwise oversized words overflow the frame unhyphenated).
            split = None
            if hyph is not None and len(item['clusters']) >= 4:
                split = _try_hyphen(item['clusters'], hyph,
                                    doc.frame_width - width - sp_w)
            if split is not None:
                head, tail = split
                line.append({'clusters': head, 'space': item['space'],
                             'cont': item['cont']})
                items[k] = {'clusters': tail, 'space': None, 'cont': True}
            elif not line:
                line.append(item)           # unbreakable + empty line: overflow
                k += 1
            lines.append(line)
            line = []
            width = 0.0
        if line:
            lines.append(line)

        # Widest line of the paragraph — the anchor for right/centre when there
        # is NO frame. Without a frame there is no right edge to align against,
        # and the old x = -line_width made the text END at the origin and grow
        # leftwards, i.e. away from it: right-align ran the wrong way.
        para_width = 0.0
        if tf is None and doc.frame_width <= 0 \
                and para.align in ('right', 'center'):
            for _items in lines:
                _cl = []
                for _k, _it in enumerate(_items):
                    if _k > 0 and _it['space']:
                        _cl.append(_it['space'])
                    _cl.extend(_it['clusters'])
                para_width = max(para_width, _measure(_cl))

        # 3) place the lines.
        for li, line_items in enumerate(lines):
            line_clusters = []
            gap_count = 0
            for k2, item in enumerate(line_items):
                if k2 > 0 and item['space']:
                    line_clusters.append(item['space'])
                    gap_count += 1
                if not item['cont']:
                    line_clusters.append(None)   # word boundary marker
                line_clusters.extend(item['clusters'])

            flat = [c for c in line_clusters if c is not None]
            line_width = _measure(flat)
            line_size = max(c.run.size for c in flat)

            # Leading belongs BEFORE the line, not after it. The advance used to
            # be taken after placing, so every line paid the PREVIOUS line's
            # height — across a paragraph break that is the wrong one: a 1.6x
            # heading following a 0.4x line only got the small line's leading
            # and rode up into it (editor and viewport disagreed). Within a
            # paragraph of one size nothing changes; only size changes are fixed.
            if not first_line:
                y -= para.line_spacing * line_size
            first_line = False

            gap_bonus = 0.0
            if tf is not None:
                # anchor X follows the paragraph's align, NOT the frame:
                # left -> x 0 at line start, center -> x 0 in the middle,
                # right -> x 0 at line end. Centring every line on 0 also
                # puts the middle of the widest line on 0 —
                # exactly the point the IES side sends as frame. Only
                # TypeOp knows the text width, so the offset is applied here.
                if para.align == 'center':
                    x = -line_width / 2.0
                elif para.align == 'right':
                    x = -line_width
                else:
                    x = 0.0
                    if para.align == 'justify' and doc.frame_width > 0 \
                            and gap_count > 0 and li < len(lines) - 1:
                        gap_bonus = (doc.frame_width - line_width) / gap_count
            elif para.align == 'center':
                x = (para_width - line_width) / 2.0 if doc.frame_width <= 0 \
                    else (doc.frame_width - line_width) / 2.0
            elif para.align == 'right':
                x = (para_width - line_width) if doc.frame_width <= 0 \
                    else doc.frame_width - line_width
            else:
                x = 0.0
                # justify: distribute the leftover width across word gaps —
                # except on the paragraph's last line.
                if para.align == 'justify' and doc.frame_width > 0 \
                        and gap_count > 0 and li < len(lines) - 1:
                    gap_bonus = (doc.frame_width - line_width) / gap_count

            prev = None
            for c in line_clusters:
                if c is None:              # new word begins
                    word_index += 1
                    continue
                if prev is not None and prev.run is c.run:
                    x += prev.face.kern(prev.glyph, c.glyph) * prev.scale
                if c.char != ' ':
                    placed.append(PlacedGlyph(
                        c.glyph, c.face, x,
                        y + c.run.baseline_shift * c.run.size,
                        c.scale, c.char, c.run.material,
                        char_index, word_index - 1, line_index, c.run,
                        para))
                    char_index += 1
                x += c.advance
                if c.char == ' ' and gap_bonus:
                    x += gap_bonus
                prev = c

            line_index += 1

        y -= para.space_after * max(r.size for r in para.runs)

        if tf is not None:
            # flow pointer back to its state BEFORE the label: the next
            # paragraph without a matrix stacks as if the label had never
            # existed (the label's spaceAfter included).
            y, first_line = flow_y, flow_first

    stats = {'chars': char_index, 'words': word_index, 'lines': line_index}
    _flow_frames(placed, getattr(doc, 'frame_height', 0.0),
                 getattr(doc, 'frame_advance', (0.0, 0.0)))
    return placed, stats
