"""Pytest configuration.

The modules ``models``, ``api`` and ``counter`` do not depend on Home
Assistant, so the tests can import them without installing Home Assistant.
A lightweight package is registered in ``sys.modules`` to avoid executing the
Home Assistant dependent ``custom_components/duranceluberon/__init__.py``.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = ROOT / "custom_components" / "duranceluberon"

if "custom_components" not in sys.modules:
    root_pkg = types.ModuleType("custom_components")
    root_pkg.__path__ = [str(ROOT / "custom_components")]
    sys.modules["custom_components"] = root_pkg

_PACKAGE_NAME = "custom_components.duranceluberon"
if _PACKAGE_NAME not in sys.modules:
    integration_pkg = types.ModuleType(_PACKAGE_NAME)
    integration_pkg.__path__ = [str(PACKAGE_DIR)]
    sys.modules[_PACKAGE_NAME] = integration_pkg
