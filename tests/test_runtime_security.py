"""Regression checks for the ImageMath defense and scoped audit exception."""

import importlib
import sys
from types import ModuleType

import pytest

from scripts.release.audit_dependencies import ADVISORY, evaluate
from services.runtime_security import IMAGE_MATH_MODULES, block_unused_image_math


def test_app_keeps_vulnerable_pillow_modules_unavailable(client):
    assert client.get("/health").status_code == 200
    for name in IMAGE_MATH_MODULES:
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(name)
    assert importlib.import_module("PIL.Image").new("RGB", (1, 1)).size == (1, 1)


def test_guard_rejects_an_already_loaded_module(monkeypatch):
    monkeypatch.setitem(sys.modules, "PIL.ImageMath", ModuleType("PIL.ImageMath"))
    with pytest.raises(RuntimeError, match="imported before"):
        block_unused_image_math()


def test_audit_exception_applies_to_one_advisory_and_version():
    matching = {"id": "GHSA-rr9w-vmjp-9cg9", "aliases": [ADVISORY]}
    other = {"id": "GHSA-0000-0000-0000", "aliases": []}
    failures, mitigated = evaluate(
        [
            {"name": "Pillow", "version": "13.0.0", "vulns": [matching, other]},
            {"name": "Pillow", "version": "12.3.0", "vulns": [matching]},
            {"name": "example", "version": "1.0", "vulns": [matching]},
        ]
    )
    assert len(failures) == 3
    assert mitigated == ["Pillow 13.0.0: GHSA-rr9w-vmjp-9cg9"]
