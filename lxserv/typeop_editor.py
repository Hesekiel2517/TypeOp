# python
# -*- coding: utf-8 -*-
"""
TypeOp Editor — rich text WYSIWYG as a CustomView (V2)
======================================================
Pattern taken verbatim from passMonkey (field-verified there):
 - lxifc.CustomView: Modo provides the parent pane, we only fill it
   (CustomPane.GetParent -> lx.getQWidget) — NEVER parent it ourselves.
 - Strong widget references (_LIVE_WIDGETS) against the GC, cleanup on
   close.
 - IsHeadless guard before the bless.
 - If construction fails: error panel pointing to the Event Log instead of empty
   ("never an empty panel").
 - Scene access ONLY via commands (Qt callbacks never touch the scene
   directly); data flows back via the bridge pattern (module variables —
   commands share the process).

The editor appears in the viewport type menu under "Custom Views" and
additionally via the command typeop.editor (its own palette window).
"""

import sys
import traceback

import lx
import lxifc
import lxu.command

import typeop_meshop as core          # shared helpers + resolves bless order

VIEW_SERVER = 'typeop.editorView'
_LIVE_WIDGETS = []                    # strong references (passMonkey pattern)

# ---------------------------------------------------------------------------
# Bridge: commands <-> view (touch the scene only in command context)
# ---------------------------------------------------------------------------

bridge = {'document': '', 'item': '', 'error': ''}


def _channel_index(item, name):
    return item.ChannelLookup(name)


class CmdPullDocument(lxu.command.BasicCommand):
    """typeop.pullDocument — reads the chosen channel plus the ident of
    the selected TypeOp item into the bridge (editor refresh).
    """

    def basic_Execute(self, msg, flags):
        bridge['document'] = ''
        bridge['item'] = ''
        bridge['error'] = ''
        item = core._selected_typeop()
        if item is None:
            bridge['error'] = 'No Rich Text item selected'
            return
        try:
            scene = item.Context()
            chan_read = lx.object.ChannelRead(scene.Channels(None, 0.0))
            bridge['document'] = chan_read.String(
                item, _channel_index(item,
                                     bridge.get('channel', 'text'))) or ''
            bridge['item'] = item.Ident()
        except Exception:
            bridge['error'] = traceback.format_exc()
            core._log('pullDocument failed:\n%s' % bridge['error'])


class CmdApplyDocument(lxu.command.BasicCommand):
    """typeop.applyDocument — writes bridge['document'] into the chosen
    channel (ChannelWrite: no quoting issues with JSON) and ensures
    source=text. One call = one undo step.
    """

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        bridge['error'] = ''
        item = core._selected_typeop()
        if item is None:
            bridge['error'] = 'No Rich Text item selected'
            core._log('applyDocument: %s' % bridge['error'])
            return
        try:
            scene = item.Context()
            chan_write = lx.object.ChannelWrite(
                scene.Channels(lx.symbol.s_ACTIONLAYER_EDIT, 0.0))
            chan = bridge.get('channel', 'text')
            chan_write.String(item, _channel_index(item, chan),
                              bridge['document'])
            if chan == 'text':
                chan_write.Integer(item, _channel_index(item, 'source'), 0)
        except Exception:
            bridge['error'] = traceback.format_exc()
            core._log('applyDocument failed:\n%s' % bridge['error'])


_EDITOR_WINDOW = [None]                 # strong reference (one window)


class CmdOpenEditor(lxu.command.BasicCommand):
    """typeop.editor — opens the editor as its own window.
    pyMop pattern: top-level QMainWindow directly with show() — NO
    layout.createOrClose (that needs a config layout definition and
    otherwise showed an empty palette), NO reparenting onto Modo's
    host window (pyMop explicitly warns against it)."""

    def basic_Execute(self, msg, flags):
        try:
            from PySide6 import QtWidgets, QtCore
            win = _EDITOR_WINDOW[0]
            if win is not None:
                try:
                    win.show()
                    win.raise_()
                    win.activateWindow()
                    return
                except Exception:
                    _EDITOR_WINDOW[0] = None
            win = QtWidgets.QMainWindow()
            win.setWindowTitle('TypeOp - Rich Text Editor')
            win.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose,
                             False)
            widget = _build_widget(win)
            win.setCentralWidget(widget)
            win.resize(600, 680)
            _EDITOR_WINDOW[0] = win
            try:
                win.show()                       # defensive (pyMop pattern)
            except Exception:
                core._log('Editor show() failed:\n%s'
                          % traceback.format_exc())
        except Exception:
            core._log('typeop.editor could not create a window - '
                      'alternative: set any viewport to "Custom Views '
                      '> TypeOp Rich Text Editor".\n%s'
                      % traceback.format_exc())


# ---------------------------------------------------------------------------
# Qt widget (PySide6 — imported lazily so headless hosts load cleanly)
# ---------------------------------------------------------------------------

def _build_widget(parent):
    from PySide6 import QtWidgets, QtGui, QtCore
    from typeop_engine import fontindex, editor_doc

    class EditorWidget(QtWidgets.QWidget):

        def __init__(self, parent=None):
            from PySide6 import QtGui
            super(EditorWidget, self).__init__(parent)
            self._base_point = 13.0
            self._live = False
            # custom format property: the full font index NAME
            # ("DejaVu Sans Bold Oblique") — the source of truth,
            # Qt bold/italic is display only.
            EditorWidget.PROP_FONTNAME = \
                int(QtGui.QTextFormat.Property.UserProperty) + 1
            EditorWidget.PROP_LS = \
                int(QtGui.QTextFormat.Property.UserProperty) + 2
            EditorWidget.PROP_SA = \
                int(QtGui.QTextFormat.Property.UserProperty) + 3
            self._build_ui()
            self._refresh_styles()
            self._pull()

        # -- UI ----------------------------------------------------------
        def _build_ui(self):
            from PySide6 import QtWidgets, QtCore
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(4, 4, 4, 4)

            bar = QtWidgets.QHBoxLayout()
            self.font_combo = QtWidgets.QComboBox()
            self.font_combo.setEditable(True)
            self.font_combo.setMinimumWidth(160)
            try:
                fams = sorted({n.rsplit(' Bold', 1)[0].rsplit(' Italic', 1)[0]
                               for n in fontindex.families(
                                   extra_dirs=(core._FONTS,))})
            except Exception:
                fams = []
            self.font_combo.addItems(fams or ['DejaVu Sans'])
            bar.addWidget(self.font_combo)

            self.style_combo = QtWidgets.QComboBox()
            self.style_combo.setMinimumWidth(110)
            self.style_combo.setToolTip('Font style - shows the styles '
                                        'actually installed for this '
                                        'family')
            bar.addWidget(self.style_combo)

            self.size_spin = QtWidgets.QDoubleSpinBox()
            self.size_spin.setRange(0.1, 20.0)
            self.size_spin.setSingleStep(0.25)
            self.size_spin.setValue(1.0)
            self.size_spin.setPrefix('x ')
            self.size_spin.setToolTip('Size factor relative to the '
                                      'Size channel')
            bar.addWidget(self.size_spin)

            self.btn_bold = QtWidgets.QToolButton()
            self.btn_bold.setText('B')
            self.btn_bold.setCheckable(True)
            self.btn_italic = QtWidgets.QToolButton()
            self.btn_italic.setText('I')
            self.btn_italic.setCheckable(True)
            f = self.btn_bold.font(); f.setBold(True)
            self.btn_bold.setFont(f)
            f = self.btn_italic.font(); f.setItalic(True)
            self.btn_italic.setFont(f)
            bar.addWidget(self.btn_bold)
            bar.addWidget(self.btn_italic)

            bar2 = QtWidgets.QHBoxLayout()
            self.align_group = []
            for token, label, tip in (
                    ('left', 'L', 'Align left'),
                    ('center', 'Z', 'Centered'),
                    ('right', 'R', 'Align right'),
                    ('justify', 'B', 'Justify (needs a frame width '
                                     'on the item)')):
                b = QtWidgets.QToolButton()
                b.setText(label)
                b.setToolTip(tip)
                b.setCheckable(True)
                b.setProperty('alignToken', token)
                bar2.addWidget(b)
                self.align_group.append(b)

            self.mat_combo = QtWidgets.QComboBox()
            self.mat_combo.setToolTip(
                'Material ptag of the selection. The text color in the '
                'editor is an identifying color per material - NOT '
                'the render color.')
            self.mat_combo.setEditable(True)
            self.mat_combo.addItems(['Default', 'Highlight'])
            self.mat_combo.setToolTip('Material tag of the selection '
                                      '(appears in the Shader Tree)')
            bar2.addSpacing(10)
            self.ls_spin = QtWidgets.QDoubleSpinBox()
            self.ls_spin.setRange(0.8, 5.0)
            self.ls_spin.setSingleStep(0.1)
            self.ls_spin.setValue(1.6)
            self.ls_spin.setPrefix('Line x ')
            self.ls_spin.setToolTip('Line spacing of this paragraph '
                                    '(multiples of the font size)')
            bar2.addWidget(self.ls_spin)
            self.sa_spin = QtWidgets.QDoubleSpinBox()
            self.sa_spin.setRange(0.0, 5.0)
            self.sa_spin.setSingleStep(0.1)
            self.sa_spin.setValue(0.6)
            self.sa_spin.setPrefix('After x ')
            self.sa_spin.setToolTip('Extra space after this paragraph')
            bar2.addWidget(self.sa_spin)
            bar2.addSpacing(10)
            bar2.addWidget(self.mat_combo)
            bar2.addStretch(1)
            bar.addStretch(1)
            lay.addLayout(bar)
            lay.addLayout(bar2)

            self.edit = QtWidgets.QTextEdit()
            self.edit.setAcceptRichText(True)
            base = self.edit.font()
            base.setPointSizeF(self._base_point)
            self.edit.setFont(base)
            self.edit.document().setDocumentMargin(14)
            # match the look to Modo (dark, calm)
            self.setStyleSheet(
                'QWidget { background: #2b2b2b; color: #d8d8d8; }'
                'QTextEdit { background: #1f1f1f; color: #eaeaea;'
                '  border: 1px solid #444; border-radius: 3px; }'
                'QToolButton, QPushButton { background: #3a3a3a;'
                '  border: 1px solid #505050; border-radius: 3px;'
                '  padding: 3px 10px; }'
                'QToolButton:checked { background: #5a7aa0; }'
                'QPushButton:hover, QToolButton:hover'
                '  { background: #464646; }'
                'QComboBox, QDoubleSpinBox { background: #1f1f1f;'
                '  border: 1px solid #505050; border-radius: 3px;'
                '  padding: 2px 6px; }')
            lay.addWidget(self.edit, 1)

            foot = QtWidgets.QHBoxLayout()
            self.item_label = QtWidgets.QLabel('—')
            foot.addWidget(self.item_label, 1)
            self.chk_target = QtWidgets.QCheckBox('Morph target')
            self.chk_target.setToolTip(
                'Load/Apply use the MORPH TARGET text instead of the '
                'text channel. Formatting counts: characters morph into '
                'the target font, style and size (factor relative to '
                'item size). Materials and alignment of the target are '
                'ignored.')
            foot.addWidget(self.chk_target)
            self.chk_live = QtWidgets.QCheckBox('Live')
            self.chk_live.setToolTip('Apply automatically when typing pauses')
            foot.addWidget(self.chk_live)
            btn_pull = QtWidgets.QPushButton('Load')
            btn_apply = QtWidgets.QPushButton('Apply')
            foot.addWidget(btn_pull)
            foot.addWidget(btn_apply)
            lay.addLayout(foot)

            # wiring: 'activated' instead of 'currentTextChanged' —
            # editable combos otherwise fire per KEYSTROKE and while
            # being set programmatically (formatting spam, recursion with
            # _sync_bar). Typed input is confirmed by Enter/focus change.
            self._syncing = False
            self.font_combo.activated.connect(
                lambda _i: self._family_changed())
            self.font_combo.lineEdit().editingFinished.connect(
                self._family_changed)
            self.style_combo.activated.connect(
                lambda _i: self._apply_font())
            for b in self.align_group:
                b.clicked.connect(self._align_clicked)
            self.ls_spin.valueChanged.connect(self._spacing_changed)
            self.sa_spin.valueChanged.connect(self._spacing_changed)
            self.size_spin.valueChanged.connect(self._fmt_size)
            self.btn_bold.toggled.connect(self._fmt_bold)
            self.btn_italic.toggled.connect(self._fmt_italic)
            self.mat_combo.activated.connect(
                lambda _i: self._fmt_material(self.mat_combo.currentText()))
            self.mat_combo.lineEdit().editingFinished.connect(
                lambda: self._fmt_material(self.mat_combo.currentText()))
            btn_pull.clicked.connect(self._pull)
            btn_apply.clicked.connect(self._apply)
            self.edit.cursorPositionChanged.connect(self._sync_bar)
            # keyboard as everywhere: Ctrl+B / Ctrl+I
            from PySide6 import QtGui as _QtGui
            _QtGui.QShortcut(_QtGui.QKeySequence.StandardKey.Bold, self,
                             activated=self.btn_bold.toggle)
            _QtGui.QShortcut(_QtGui.QKeySequence.StandardKey.Italic, self,
                             activated=self.btn_italic.toggle)

            self._debounce = QtCore.QTimer(self)
            self._debounce.setSingleShot(True)
            self._debounce.setInterval(700)
            self._debounce.timeout.connect(self._apply)
            self.edit.textChanged.connect(self._maybe_live)

        # -- Formatting ----------------------------------------------------
        def _merge(self, fmt):
            cur = self.edit.textCursor()
            cur.mergeCharFormat(fmt)
            self.edit.mergeCurrentCharFormat(fmt)

        PROP_FONTNAME = None   # set in __init__ (QTextFormat enum)

        def _refresh_styles(self, keep=None):
            from typeop_engine import fontindex
            fam = self.font_combo.currentText().strip()
            try:
                sts = fontindex.styles(fam, extra_dirs=(core._FONTS,))
            except Exception:
                sts = []
            self.style_combo.blockSignals(True)
            self.style_combo.clear()
            self.style_combo.addItems(sts or ['Regular'])
            if keep and keep in (sts or []):
                self.style_combo.setCurrentText(keep)
            self.style_combo.blockSignals(False)
            # offer B/I only when the family HAS such styles
            low = [s.lower() for s in sts]
            self.btn_bold.setEnabled(any('bold' in s for s in low))
            self.btn_italic.setEnabled(
                any(('italic' in s or 'oblique' in s) for s in low))

        def _family_changed(self):
            if self._syncing:
                return
            self._refresh_styles()
            self._apply_font()

        def _full_font_name(self):
            fam = self.font_combo.currentText().strip()
            style = self.style_combo.currentText().strip()
            return fam if style in ('', 'Regular') \
                else '%s %s' % (fam, style)

        def _apply_font(self):
            if self._syncing:
                return
            from PySide6 import QtGui
            name = self._full_font_name()
            style = self.style_combo.currentText().lower()
            fmt = QtGui.QTextCharFormat()
            fmt.setFontFamilies([self.font_combo.currentText().strip()])
            fmt.setProperty(self.PROP_FONTNAME, name)
            # display in the editor field: bold/italic from the style name
            fmt.setFontWeight(QtGui.QFont.Weight.Bold if 'bold' in style
                              else QtGui.QFont.Weight.Normal)
            fmt.setFontItalic('italic' in style or 'oblique' in style)
            self._merge(fmt)
            self._sync_bi_from_style()

        def _sync_bi_from_style(self):
            style = self.style_combo.currentText().lower()
            for b, on in ((self.btn_bold, 'bold' in style),
                          (self.btn_italic,
                           'italic' in style or 'oblique' in style)):
                b.blockSignals(True)
                b.setChecked(on)
                b.blockSignals(False)

        def _pick_style(self, want_bold, want_italic):
            """Pick the matching style for the B/I request from the list."""
            items = [self.style_combo.itemText(i)
                     for i in range(self.style_combo.count())]

            def score(s):
                low = s.lower()
                b = 'bold' in low
                i = 'italic' in low or 'oblique' in low
                extra = len(low.replace('bold', '').replace('italic', '')
                            .replace('oblique', '').strip())
                return ((b != want_bold) + (i != want_italic), extra)

            if items:
                self.style_combo.setCurrentText(min(items, key=score))
            self._apply_font()

        PROP_LS = None    # QTextBlockFormat property: line spacing
        PROP_SA = None    # ditto: space after

        def _spacing_changed(self, _v=None):
            if self._syncing:
                return
            from PySide6 import QtGui
            bf = QtGui.QTextBlockFormat()
            ls = self.ls_spin.value()
            sa = self.sa_spin.value()
            bf.setProperty(self.PROP_LS, ls)
            bf.setProperty(self.PROP_SA, sa)
            bf.setLineHeight(ls * 100.0,
                             QtGui.QTextBlockFormat.LineHeightTypes
                             .ProportionalHeight.value)
            # The control only ever STORED spaceAfter, it never drew it — the
            # same omission the loader had. Without this the "After" spinner
            # looks dead: the value is kept, the layout does not move.
            bf.setBottomMargin(sa * self._cursor_px())
            self.edit.textCursor().mergeBlockFormat(bf)
            self._maybe_live()

        def _cursor_px(self):
            """Pixel size of the largest run in the block under the cursor —
            spaceAfter is a FACTOR of the size, as in the engine."""
            try:
                cur = self.edit.textCursor()
                block = cur.block()
                px = 0.0
                it = block.begin()
                while not it.atEnd():
                    frag = it.fragment()
                    if frag.isValid():
                        px = max(px, frag.charFormat().fontPointSize())
                    it += 1
                if px <= 0.0:
                    px = float(self.edit.document().defaultFont()
                               .pointSizeF() or 12.0)
                return px
            except Exception:
                return 12.0

        def _align_clicked(self):
            from PySide6 import QtGui, QtCore
            sender = self.sender()
            token = sender.property('alignToken')
            for b in self.align_group:
                b.blockSignals(True)
                b.setChecked(b is sender)
                b.blockSignals(False)
            amap = {'left': QtCore.Qt.AlignmentFlag.AlignLeft,
                    'center': QtCore.Qt.AlignmentFlag.AlignHCenter,
                    'right': QtCore.Qt.AlignmentFlag.AlignRight,
                    'justify': QtCore.Qt.AlignmentFlag.AlignJustify}
            cur = self.edit.textCursor()
            bf = QtGui.QTextBlockFormat()
            bf.setAlignment(amap[token])
            cur.mergeBlockFormat(bf)
            self._maybe_live()

        def _fmt_size(self, factor):
            if self._syncing:
                return
            from PySide6 import QtGui
            fmt = QtGui.QTextCharFormat()
            fmt.setFontPointSize(self._base_point * factor)
            self._merge(fmt)

        def _fmt_bold(self, on):
            if self._syncing:
                return
            self._pick_style(bool(on), self.btn_italic.isChecked())

        def _fmt_italic(self, on):
            if self._syncing:
                return
            self._pick_style(self.btn_bold.isChecked(), bool(on))

        @staticmethod
        def _mat_color(name):
            """Deterministic colour per material NAME — only serves to
            tell them apart in the editor, it is NOT the render colour."""
            from PySide6 import QtGui
            h = 0
            for ch in name:
                h = (h * 131 + ord(ch)) % 100003
            return QtGui.QColor.fromHsvF((h % 360) / 360.0, 0.55, 0.95)

        def _fmt_material(self, name):
            if self._syncing:
                return
            from PySide6 import QtGui
            fmt = QtGui.QTextCharFormat()
            name = name.strip()
            fmt.setProperty(QtGui.QTextFormat.Property.UserProperty, name)
            if name and name != 'Default':
                fmt.setForeground(self._mat_color(name))
            else:
                fmt.setForeground(QtGui.QColor('#eaeaea'))
            self._merge(fmt)

        def _sync_bar(self):
            """Toolbar follows the cursor — font, size, B/I, material.
            _syncing prevents the programmatic updates from reformatting
            back as a user action."""
            from PySide6 import QtGui
            self._syncing = True
            try:
                fmt = self.edit.currentCharFormat()
                self.btn_bold.setChecked(fmt.fontWeight() > 50 + 12)
                self.btn_italic.setChecked(fmt.fontItalic())
                from PySide6 import QtCore
                full = fmt.property(self.PROP_FONTNAME)
                fams = fmt.fontFamilies()
                fam = (fams[0] if fams else '').strip()
                style = 'Regular'
                if isinstance(full, str) and full:
                    if fam and full.lower().startswith(fam.lower()):
                        style = full[len(fam):].strip() or 'Regular'
                    else:
                        fam = full
                if fam:
                    self.font_combo.setCurrentText(fam)
                self._refresh_styles(keep=style)
                self.style_combo.setCurrentText(style)
                # Qt.Alignment flags are NOT hashable (live traceback)
                # -> int comparison instead of dict lookup.
                ba = int(self.edit.textCursor().blockFormat().alignment()
                         & QtCore.Qt.AlignmentFlag.AlignHorizontal_Mask)
                bf_cur = self.edit.textCursor().blockFormat()
                ls = bf_cur.property(self.PROP_LS)
                sa = bf_cur.property(self.PROP_SA)
                self.ls_spin.setValue(float(ls) if ls else 1.6)
                self.sa_spin.setValue(float(sa) if sa is not None else 0.6)
                cur_tok = 'left'
                for flag, tok in (
                        (QtCore.Qt.AlignmentFlag.AlignHCenter, 'center'),
                        (QtCore.Qt.AlignmentFlag.AlignRight, 'right'),
                        (QtCore.Qt.AlignmentFlag.AlignJustify, 'justify')):
                    if ba == int(flag):
                        cur_tok = tok
                for b in self.align_group:
                    b.setChecked(b.property('alignToken') == cur_tok)
                size = fmt.fontPointSize() or self._base_point
                self.size_spin.setValue(size / self._base_point)
                mat = fmt.property(QtGui.QTextFormat.Property.UserProperty)
                self.mat_combo.setCurrentText(
                    mat if isinstance(mat, str) and mat else 'Default')
            finally:
                self._syncing = False

        def _maybe_live(self):
            if self.chk_live.isChecked():
                self._debounce.start()

        # -- Serialization --------------------------------------------------
        def _to_json(self):
            from PySide6 import QtGui
            from PySide6 import QtCore
            doc = self.edit.document()
            blocks = []
            aligns = []
            spacings = []
            amap = {int(QtCore.Qt.AlignmentFlag.AlignHCenter): 'center',
                    int(QtCore.Qt.AlignmentFlag.AlignRight): 'right',
                    int(QtCore.Qt.AlignmentFlag.AlignJustify): 'justify'}
            block = doc.begin()
            while block.isValid():
                runs = []
                it = block.begin()
                while not it.atEnd():
                    frag = it.fragment()
                    if frag.isValid():
                        fmt = frag.charFormat()
                        full = fmt.property(self.PROP_FONTNAME)
                        fams = fmt.fontFamilies()
                        family = (fams[0] if fams else '') or ''
                        size = fmt.fontPointSize() or self._base_point
                        mat = fmt.property(
                            QtGui.QTextFormat.Property.UserProperty)
                        runs.append({
                            'text': frag.text(),
                            'font_name': full if isinstance(full, str)
                            else '',
                            'family': family,
                            'bold': fmt.fontWeight() > 50 + 12,
                            'italic': fmt.fontItalic(),
                            'size_factor': size / self._base_point,
                            'material': mat if isinstance(mat, str) else '',
                        })
                    it += 1
                blocks.append(runs)
                bf = block.blockFormat()
                ba = int(bf.alignment()
                         & QtCore.Qt.AlignmentFlag.AlignHorizontal_Mask)
                aligns.append(amap.get(ba, 'left'))
                ls = bf.property(self.PROP_LS)
                sa = bf.property(self.PROP_SA)
                spacings.append((float(ls) if ls else 1.6,
                                 float(sa) if sa is not None else 0.6))
                block = block.next()
            return editor_doc.blocks_to_json(blocks, aligns, spacings)

        def _block_px(self, blockdata):
            """Pixel height of this paragraph's largest run — spaceAfter is a
            FACTOR of the size, exactly as the engine treats it."""
            base = 0.0
            try:
                base = float(self.document().defaultFont().pointSizeF())
            except Exception:
                pass
            if base <= 0.0:
                base = 12.0
            factor = 1.0
            for r in blockdata.get('runs', []):
                try:
                    factor = max(factor, float(r.get('sizeFactor', 1.0)))
                except (TypeError, ValueError):
                    pass
            return base * factor

        def _from_json(self, text):
            from PySide6 import QtGui
            import json as _json
            self.edit.blockSignals(True)
            self.edit.clear()
            try:
                if not text.strip().startswith('{'):
                    self.edit.setPlainText(text)   # Markdown: show raw
                    return
                from PySide6 import QtCore
                data = _json.loads(text)
                cur = self.edit.textCursor()
                amap = {'center': QtCore.Qt.AlignmentFlag.AlignHCenter,
                        'right': QtCore.Qt.AlignmentFlag.AlignRight,
                        'justify': QtCore.Qt.AlignmentFlag.AlignJustify,
                        'left': QtCore.Qt.AlignmentFlag.AlignLeft}
                first = True
                for blockdata in data.get('blocks', []):
                    bf = QtGui.QTextBlockFormat()
                    bf.setAlignment(amap.get(
                        blockdata.get('align', 'left'),
                        QtCore.Qt.AlignmentFlag.AlignLeft))
                    ls = float(blockdata.get('lineSpacing', 1.6))
                    sa = float(blockdata.get('spaceAfter', 0.6))
                    bf.setProperty(self.PROP_LS, ls)
                    bf.setProperty(self.PROP_SA, sa)
                    bf.setLineHeight(ls * 100.0,
                                     QtGui.QTextBlockFormat.LineHeightTypes
                                     .ProportionalHeight.value)
                    # spaceAfter was only STORED, never drawn — the editor
                    # stacked paragraphs flush while the engine inserted
                    # 0.6 x size between them. That was the gap between editor
                    # and viewport. The engine scales it by the paragraph's own
                    # size, so scale the margin the same way.
                    px = self._block_px(blockdata)
                    bf.setBottomMargin(sa * px)
                    if first:
                        cur.setBlockFormat(bf)
                    else:
                        cur.insertBlock(bf)
                    first = False
                    for r in blockdata.get('runs', []):
                        fmt = QtGui.QTextCharFormat()
                        name = (r.get('font') or '').strip()
                        low = name.lower()
                        bold = 'bold' in low
                        italic = 'italic' in low or 'oblique' in low
                        family = name
                        for tok in (' Bold Oblique', ' Bold Italic',
                                    ' Oblique', ' Italic', ' Bold'):
                            if family.endswith(tok):
                                family = family[: -len(tok)]
                                break
                        if family:
                            fmt.setFontFamilies([family.strip()])
                        if name:
                            fmt.setProperty(self.PROP_FONTNAME, name)
                        fmt.setFontWeight(QtGui.QFont.Weight.Bold if bold
                                          else QtGui.QFont.Weight.Normal)
                        fmt.setFontItalic(italic)
                        fmt.setFontPointSize(
                            self._base_point * r.get('sizeFactor', 1.0))
                        if r.get('material'):
                            fmt.setProperty(
                                QtGui.QTextFormat.Property.UserProperty,
                                r['material'])
                            fmt.setForeground(
                                self._mat_color(r['material']))
                        cur.insertText(r.get('text', ''), fmt)
            except Exception:
                core._log('Editor: document not readable:\n%s'
                          % traceback.format_exc())
                self.edit.setPlainText(text)
            finally:
                self.edit.blockSignals(False)
                self._sync_bar()

        # -- Modo hookup (only via commands, passMonkey rule) ------------
        def _pull(self):
            bridge['channel'] = 'morphText' \
                if getattr(self, 'chk_target', None) \
                and self.chk_target.isChecked() else 'text'
            lx.eval('typeop.pullDocument')
            if bridge['error']:
                self.item_label.setText(bridge['error'])
                return
            self.item_label.setText('Item: %s' % bridge['item'])
            self._from_json(bridge['document'])

        def _apply(self):
            bridge['document'] = self._to_json()
            bridge['channel'] = 'morphText' \
                if getattr(self, 'chk_target', None) \
                and self.chk_target.isChecked() else 'text'
            lx.eval('typeop.applyDocument')
            if bridge['error']:
                self.item_label.setText('Error — see Event Log')

    return EditorWidget(parent)


def _error_panel(parent, err):
    """"Never an empty panel": show an error instead of nothing (passMonkey pattern)."""
    from PySide6 import QtWidgets
    w = QtWidgets.QLabel(
        'TypeOp Editor could not start.\n'
        'Details in the Event Log ([TypeOp]).', parent)
    w.setWordWrap(True)
    core._log('EditorView construction failed:\n%s' % err)
    return w


# ---------------------------------------------------------------------------
# CustomView server (passMonkey pattern, verified)
# ---------------------------------------------------------------------------

class TypeOpEditorView(lxifc.CustomView):

    def customview_Init(self, pane):
        if pane is None:
            return False
        custom_pane = lx.object.CustomPane(pane)
        if not custom_pane.test():
            return False
        parent_handle = custom_pane.GetParent()
        parent = lx.getQWidget(parent_handle)
        if parent is None:
            return False
        from PySide6 import QtWidgets
        layout = QtWidgets.QVBoxLayout(parent)
        layout.setContentsMargins(2, 2, 2, 2)
        try:
            widget = _build_widget(parent)
        except Exception:
            widget = _error_panel(parent, traceback.format_exc())
        layout.addWidget(widget)
        _LIVE_WIDGETS.append(widget)
        return True

    def customview_Cleanup(self, pane):
        try:
            del _LIVE_WIDGETS[:]
        except Exception:
            pass
        return True


# ---------------------------------------------------------------------------
# bless
# ---------------------------------------------------------------------------

lx.bless(CmdPullDocument, 'typeop.pullDocument')
lx.bless(CmdApplyDocument, 'typeop.applyDocument')
lx.bless(CmdOpenEditor, 'typeop.editor')

try:
    _headless = lx.service.Platform().IsHeadless()
except Exception:
    _headless = True
if not _headless:
    lx.bless(TypeOpEditorView, VIEW_SERVER, {
        lx.symbol.sSRV_USERNAME: 'TypeOp Rich Text Editor',
    })
    core._log('EditorView registered (%s)' % VIEW_SERVER)
else:
    core._log('Headless: EditorView skipped, commands active')
