"""Plug-in verbs: each module here (name not starting with '_') defines
`register(subparsers)`, which adds its verb to the CLI parser. cli.py calls
register_all once, so a new verb is a new file and never an edit to cli.py."""

from __future__ import annotations

import importlib
import pkgutil
import sys


def register_all(subparsers, package=None):
    """Import every public module of `package` (default: this one), in sorted
    order, and call its register(subparsers)."""
    package = package or sys.modules[__name__]
    names = sorted(m.name for m in pkgutil.iter_modules(package.__path__)
                   if not m.name.startswith("_"))
    for name in names:
        module = importlib.import_module(f"{package.__name__}.{name}")
        if not hasattr(module, "register"):
            raise ImportError(f"{module.__name__} defines no register(subparsers)")
        module.register(subparsers)
