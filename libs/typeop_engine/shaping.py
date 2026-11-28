# -*- coding: utf-8 -*-
"""
shaping.py — font loading, metrics, kerning (fontTools, pure Python)
====================================================================
FontFace wraps a font file: cmap, advances, cap height and a
kerning function from GPOS PairPos (format 1 and 2, incl. extension lookups)
with fallback to the legacy kern table. If GPOS parsing fails on
an exotic font, everything continues without kerning (warning, not crash).
"""

from fontTools.ttLib import TTFont


class FontFace(object):
    _cache = {}

    @classmethod
    def get(cls, path, axes=None):
        """One FontFace per (file, axis values). axes: e.g. {'wght': 700} —
        variable fonts are turned into static instances via
        fontTools.varLib.instancer; the cache key carries the axes so
        outline and metric caches stay per instance.
        """
        if axes:
            key = '%s|%s' % (path, ','.join(
                '%s=%g' % kv for kv in sorted(axes.items())))
        else:
            key = path
        face = cls._cache.get(key)
        if face is None:
            face = cls._cache[key] = FontFace(path, axes=axes,
                                              cache_key=key)
        return face

    def variable_axes(self):
        """{tag: (min, default, max)} of the fvar axes (empty = static)."""
        fvar = self.font.get('fvar')
        if not fvar:
            return {}
        return {a.axisTag: (a.minValue, a.defaultValue, a.maxValue)
                for a in fvar.axes}

    def __init__(self, path, axes=None, cache_key=None):
        # reference formats: "path" or "path::N" (font N of a .ttc collection)
        self.path = path
        font_number = -1
        real_path = path
        if '::' in path:
            real_path, _, num = path.rpartition('::')
            font_number = int(num)
        lazy = not axes                     # instancer needs full tables
        if font_number >= 0:
            self.font = TTFont(real_path, lazy=lazy,
                               fontNumber=font_number)
        else:
            self.font = TTFont(real_path, lazy=lazy)
        if axes:
            fvar = self.font.get('fvar')
            if fvar:
                limits = {}
                for a in fvar.axes:
                    if a.axisTag in axes:
                        v = max(a.minValue, min(a.maxValue,
                                                float(axes[a.axisTag])))
                        limits[a.axisTag] = v
                if limits:
                    from fontTools.varLib import instancer
                    self.font = instancer.instantiateVariableFont(
                        self.font, limits, inplace=True)
            self.path = cache_key or path   # synthetic path -> own
                                            # outline/tess caches
        self.upem = self.font['head'].unitsPerEm
        self.cmap = self.font.getBestCmap()
        self.glyph_set = self.font.getGlyphSet()
        self.hmtx = self.font['hmtx']
        self.cap_height = self._cap_height()
        self.ascender = self.font['hhea'].ascent
        self.descender = self.font['hhea'].descent  # negative
        self.warnings = []
        self._kern = self._build_kerning()

    # -- Metrics -------------------------------------------------------------

    def _cap_height(self):
        os2 = self.font.get('OS/2')
        cap = getattr(os2, 'sCapHeight', 0) if os2 else 0
        if cap and cap > 0:
            return cap
        # fallback: measure yMax of 'H'
        name = self.cmap.get(ord('H'))
        if name:
            from fontTools.pens.boundsPen import BoundsPen
            pen = BoundsPen(self.glyph_set)
            self.glyph_set[name].draw(pen)
            if pen.bounds:
                return pen.bounds[3]
        return int(self.upem * 0.7)

    def liga_map(self):
        """Standard ligatures (GSUB 'liga', LookupType 4) as
        {(first, next, ...): lig_glyph}, longest matched first. Pure
        fontTools — deliberately no HarfBuzz (compiled wheel = ABI
        risk); complex scripts (contextual Arabic etc.) are honestly
        out of scope, Latin typography (fi, fl, ffi) is covered.
        """
        if getattr(self, '_liga', None) is None:
            table = {}
            try:
                gsub = self.font['GSUB'].table
                idx = set()
                for fr in gsub.FeatureList.FeatureRecord:
                    if fr.FeatureTag == 'liga':
                        idx.update(fr.Feature.LookupListIndex)
                for li in sorted(idx):
                    lk = gsub.LookupList.Lookup[li]
                    for st in lk.SubTable:
                        if lk.LookupType == 7:
                            st = st.ExtSubTable
                        for first, ligs in (getattr(st, 'ligatures', None)
                                            or {}).items():
                            for L in ligs:
                                key = (first,) + tuple(L.Component)
                                table.setdefault(key, L.LigGlyph)
            except Exception:
                table = {}
            self._liga = sorted(table.items(),
                                key=lambda kv: -len(kv[0]))
            self._liga_firsts = {k[0][0] for k in self._liga}
        return self._liga

    def liga_firsts(self):
        self.liga_map()
        return self._liga_firsts

    def glyph_name(self, char):
        """Character -> glyph name; missing characters -> '.notdef' (tofu).
        """
        return self.cmap.get(ord(char)) or '.notdef'

    def advance(self, glyph_name):
        try:
            return self.hmtx[glyph_name][0]
        except KeyError:
            return self.hmtx['.notdef'][0] if '.notdef' in self.hmtx.metrics \
                else self.upem // 2

    def kern(self, left_name, right_name):
        """Kerning value in font units (usually negative) or 0.
        """
        return self._kern(left_name, right_name)

    # -- Kerning setup -------------------------------------------------------

    def _build_kerning(self):
        subtables = []           # order = lookup order
        try:
            subtables = self._gpos_kern_subtables()
        except Exception as exc:  # exotic font: continue without kerning
            self.warnings.append('GPOS kerning analysis failed: %r' % exc)

        legacy = {}
        if not subtables:
            try:
                kern = self.font.get('kern')
                if kern:
                    for st in kern.kernTables:
                        if getattr(st, 'format', None) == 0:
                            legacy.update(st.kernTable)
            except Exception as exc:
                self.warnings.append('kern table unreadable: %r' % exc)

        def kern_fn(left, right):
            # OpenType detail: the first subtable whose coverage contains
            # the left glyph decides — even when its value is 0.
            for coverage, pair_fn in subtables:
                if left in coverage:
                    return pair_fn(left, right)
            if legacy:
                return legacy.get((left, right), 0)
            return 0

        return kern_fn

    def _gpos_kern_subtables(self):
        if 'GPOS' not in self.font:
            return []
        gpos = self.font['GPOS'].table
        if gpos.FeatureList is None or gpos.LookupList is None:
            return []

        lookup_indices = []
        for rec in gpos.FeatureList.FeatureRecord:
            if rec.FeatureTag == 'kern':
                for idx in rec.Feature.LookupListIndex:
                    if idx not in lookup_indices:
                        lookup_indices.append(idx)
        lookup_indices.sort()

        subtables = []
        for li in lookup_indices:
            lookup = gpos.LookupList.Lookup[li]
            ltype = lookup.LookupType
            for st in lookup.SubTable:
                if ltype == 9:  # Extension: actual subtable unwrapped
                    inner_type = st.ExtensionLookupType
                    st = st.ExtSubTable
                else:
                    inner_type = ltype
                if inner_type != 2:      # only PairPos matters to us
                    continue
                entry = self._pairpos_subtable(st)
                if entry:
                    subtables.append(entry)
        return subtables

    @staticmethod
    def _xadv(value):
        return getattr(value, 'XAdvance', 0) if value is not None else 0

    def _pairpos_subtable(self, st):
        coverage = set(st.Coverage.glyphs)
        if st.Format == 1:
            table = {}
            for first, pair_set in zip(st.Coverage.glyphs, st.PairSet):
                row = {}
                for rec in pair_set.PairValueRecord:
                    row[rec.SecondGlyph] = self._xadv(rec.Value1)
                table[first] = row

            def fn1(left, right, _t=table):
                return _t.get(left, {}).get(right, 0)
            return (coverage, fn1)

        if st.Format == 2:
            cd1 = st.ClassDef1.classDefs if st.ClassDef1 else {}
            cd2 = st.ClassDef2.classDefs if st.ClassDef2 else {}
            matrix = []
            for c1rec in st.Class1Record:
                matrix.append([self._xadv(c2rec.Value1)
                               for c2rec in c1rec.Class2Record])

            def fn2(left, right, _cd1=cd1, _cd2=cd2, _m=matrix):
                c1 = _cd1.get(left, 0)
                c2 = _cd2.get(right, 0)
                try:
                    return _m[c1][c2]
                except IndexError:
                    return 0
            return (coverage, fn2)
        return None
