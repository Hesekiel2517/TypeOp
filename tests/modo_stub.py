# -*- coding: utf-8 -*-
"""Minimal lx/lxifc/lxu stub — just enough to IMPORT typeop_meshop.py in
plain CPython and call individual pure methods.

This is NOT the FakeMesh mock from test_kit_mock.py (which mimics
Modo's write path). It only answers the question: does a given
method compute the right thing when handed the channel values.
"""
import sys
import types


class _Sym(object):
    """lx.symbol.* — every name returns itself as a string."""
    def __getattr__(self, name):
        return name


class _AnyClass(object):
    """Placeholder for lx.object.* / lxifc.* base classes."""
    def __init__(self, *a, **kw):
        pass

    def __getattr__(self, name):
        return lambda *a, **kw: None

    def test(self):
        return False


class _AnyModule(types.ModuleType):
    """Every attribute access returns a harmless class/function."""
    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return type(name, (_AnyClass,), {})


def install():
    lx = types.ModuleType('lx')
    lx.symbol = _Sym()
    lx.object = _AnyModule('lx.object')
    lx.service = _AnyModule('lx.service')
    lx.eval = lambda *a, **kw: None
    lx.out = lambda *a, **kw: None
    lx.bless = lambda *a, **kw: None
    lx.notimpl = Exception
    lx.NotImplementedError = Exception

    lxifc = _AnyModule('lxifc')

    lxu = types.ModuleType('lxu')
    lxu.command = _AnyModule('lxu.command')
    lxu.select = _AnyModule('lxu.select')
    lxu.attributes = _AnyModule('lxu.attributes')
    lxu.object = _AnyModule('lxu.object')

    sys.modules['lx'] = lx
    sys.modules['lxifc'] = lxifc
    sys.modules['lxu'] = lxu
    sys.modules['lxu.command'] = lxu.command
    sys.modules['lxu.select'] = lxu.select
    sys.modules['lxu.attributes'] = lxu.attributes
    sys.modules['lxu.object'] = lxu.object
    return lx
