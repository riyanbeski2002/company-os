"""Screen registry: each module here (name not starting with '_') defines
SCREEN = {'key': str, 'title': str, 'factory': callable}, so a new screen is a
new file and never an edit to the app."""

from __future__ import annotations

import importlib
import pkgutil
import sys


def discover(package=None) -> list[dict]:
    """Import every public module of `package` (default: this one), in sorted
    order, and return their SCREEN dicts."""
    package = package or sys.modules[__name__]
    names = sorted(m.name for m in pkgutil.iter_modules(package.__path__)
                   if not m.name.startswith("_"))
    screens, owners = [], {}
    for name in names:
        module = importlib.import_module(f"{package.__name__}.{name}")
        screen = getattr(module, "SCREEN", None)
        if not (isinstance(screen, dict) and isinstance(screen.get("key"), str)
                and isinstance(screen.get("title"), str) and callable(screen.get("factory"))):
            raise ImportError(f"{module.__name__} defines no SCREEN = "
                              "{'key': str, 'title': str, 'factory': callable}")
        key = screen["key"]
        if key in owners:
            raise ValueError(f"duplicate screen key {key!r}: {owners[key]} and "
                             f"{module.__name__}")
        owners[key] = module.__name__
        screens.append(screen)
    return screens
