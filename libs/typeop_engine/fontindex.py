# -*- coding: utf-8 -*-
"""fontindex.py — system fonts by NAME instead of path. Scans the
platform font folders, reads only the name tables (fontTools, lazy)
and caches the index.
"""

import json
import os
import sys


def _font_dirs():
    home = os.path.expanduser('~')
    if sys.platform == 'darwin':
        dirs = ['/System/Library/Fonts', '/System/Library/Fonts/Supplemental',
                '/Library/Fonts', os.path.join(home, 'Library/Fonts')]
    elif sys.platform.startswith('win'):
        windir = os.environ.get('WINDIR', r'C:\Windows')
        dirs = [os.path.join(windir, 'Fonts'),
                os.path.join(home, r'AppData\Local\Microsoft\Windows\Fonts')]
    else:
        dirs = ['/usr/share/fonts', '/usr/local/share/fonts',
                os.path.join(home, '.fonts'),
                os.path.join(home, '.local/share/fonts')]
    return [d for d in dirs if os.path.isdir(d)]


_CACHE_FILE = os.path.expanduser('~/.typeop_fontindex.json')
_EXTS = ('.ttf', '.otf', '.ttc')

_index = None          # lowercase name -> reference
_names = None          # display names (original spelling), sorted


def _read_names(path):
    """All (fontNumber, family, style) of a font file — name table only."""
    from fontTools.ttLib import TTFont, TTCollection
    entries = []

    def one(font, num):
        name = font['name']
        family = (name.getDebugName(16) or name.getDebugName(1) or '').strip()
        style = (name.getDebugName(17) or name.getDebugName(2) or '').strip()
        if family:
            entries.append((num, family, style))

    if path.lower().endswith('.ttc'):
        coll = TTCollection(path, lazy=True)
        for i, font in enumerate(coll.fonts):
            one(font, i)
        coll.close()
    else:
        font = TTFont(path, lazy=True)
        one(font, -1)
        font.close()
    return entries


def _load_disk_cache():
    try:
        with open(_CACHE_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _save_disk_cache(cache):
    try:
        with open(_CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(cache, f)
    except Exception:
        pass                      # the cache is a convenience, not a must


def build_index(extra_dirs=(), log=None):
    """(Re)build the index. extra_dirs: e.g. the kit's fonts/ folder."""
    global _index, _names
    disk = _load_disk_cache()
    fresh = {}
    index = {}
    display = set()

    def register(ref, family, style):
        low_family = family.lower()
        s = (style or '').strip()
        if not s or s.lower() in ('regular', 'book', 'roman', 'normal'):
            index.setdefault(low_family, ref)
            display.add(family)
        key = ('%s %s' % (family, s)).strip().lower()
        index.setdefault(key, ref)
        display.add(('%s %s' % (family, s)).strip())

    for base in list(_font_dirs()) + list(extra_dirs):
        for root, _dirs, files in os.walk(base):
            for fn in files:
                if not fn.lower().endswith(_EXTS):
                    continue
                path = os.path.join(root, fn)
                try:
                    st = os.stat(path)
                    stamp = [st.st_mtime, st.st_size]
                    cached = disk.get(path)
                    if cached and cached.get('stamp') == stamp:
                        entries = [tuple(e) for e in cached['fonts']]
                    else:
                        entries = _read_names(path)
                    fresh[path] = {'stamp': stamp,
                                   'fonts': [list(e) for e in entries]}
                    for num, family, style in entries:
                        ref = path if num < 0 else '%s::%d' % (path, num)
                        register(ref, family, style)
                except Exception as exc:
                    if log:
                        log('Font unreadable, skipped: %s (%r)'
                            % (path, exc))

    _save_disk_cache(fresh)
    _index = index
    _names = sorted(display)
    return len(index)


def _ensure(extra_dirs=(), log=None):
    if _index is None:
        build_index(extra_dirs, log)


def resolve(name, extra_dirs=(), log=None):
    """Family name (optionally with style) -> font reference or None."""
    _ensure(extra_dirs, log)
    return _index.get((name or '').strip().lower())


def suggest(name, limit=5, extra_dirs=(), log=None):
    """Similar names for error messages (substring search).
    """
    _ensure(extra_dirs, log)
    needle = (name or '').strip().lower()
    hits = [n for n in _names if needle and needle in n.lower()]
    if not hits:
        first = needle.split(' ')[0]
        hits = [n for n in _names if first and first in n.lower()]
    return hits[:limit]


def styles(family, extra_dirs=(), log=None):
    """Installed styles of a family (from the index), 'Regular' first.
    Empty list if the family is unknown.
    """
    _ensure(extra_dirs, log)
    fam = (family or '').strip()
    fam_low = fam.lower()
    found = set()
    for name in (_names or []):
        low = name.lower()
        if low == fam_low:
            found.add('Regular')
        elif low.startswith(fam_low + ' '):
            found.add(name[len(fam):].strip())
    return sorted(found, key=lambda s: (s != 'Regular', s.lower()))


def families(pattern='', extra_dirs=(), log=None):
    """All known names, optionally filtered."""
    _ensure(extra_dirs, log)
    p = pattern.strip().lower()
    return [n for n in _names if p in n.lower()] if p else list(_names)
