"""Load the protocol modules without importing Home Assistant."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "refoss_em16_http"
PACKAGE = "refoss_em16_http_protocol_under_test"


def _load(name: str) -> types.ModuleType:
    if PACKAGE not in sys.modules:
        package = types.ModuleType(PACKAGE)
        package.__path__ = [str(ROOT)]  # type: ignore[attr-defined]
        package.__package__ = PACKAGE
        sys.modules[PACKAGE] = package
    full_name = f"{PACKAGE}.{name}"
    spec = importlib.util.spec_from_file_location(full_name, ROOT / f"{name}.py")
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {name}")
    module = importlib.util.module_from_spec(spec)
    module.__package__ = PACKAGE
    sys.modules[full_name] = module
    spec.loader.exec_module(module)
    return module


_CONST = _load("const")
_PROTOCOL = _load("protocol")
_ERRORS = _load("errors")
_CLIENT = _load("client")


@pytest.fixture(scope="session")
def const():
    """The integration constants module."""
    return _CONST


@pytest.fixture(scope="session")
def protocol():
    """The signing and parsing module."""
    return _PROTOCOL


@pytest.fixture(scope="session")
def errors():
    """The exception types."""
    return _ERRORS


@pytest.fixture(scope="session")
def em16_client():
    """The HTTP client module."""
    return _CLIENT
