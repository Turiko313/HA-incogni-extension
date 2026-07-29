"""Lightweight package bootstrap for API-only unit tests.

Importing ``custom_components.incogni`` normally loads Home Assistant's runtime
entrypoint. The API client itself has no Home Assistant dependency, so these
tests expose the package path without executing that entrypoint.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).parents[1]

custom_components = ModuleType("custom_components")
custom_components.__path__ = [str(ROOT / "custom_components")]
sys.modules["custom_components"] = custom_components

incogni = ModuleType("custom_components.incogni")
incogni.__path__ = [str(ROOT / "custom_components" / "incogni")]
sys.modules["custom_components.incogni"] = incogni
