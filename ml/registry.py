"""
Load the trained podium model once per process.

Artifacts live in ml/artifacts/ (``<version>.joblib`` + ``<version>.json``,
with ``LATEST`` naming the version to serve; override with
``F1LAB_MODEL_VERSION``). If no artifact exists, or it was trained with a
different feature schema, the API reports the model as unavailable — it
never trains on demand or substitutes fake predictions.
"""

import hashlib
import io
import json
import re
import logging
import os
import threading

import joblib

from ml.features import FEATURES
from ml.train import ARTIFACT_DIR, SCHEMA_VERSION

log = logging.getLogger(__name__)

_lock = threading.Lock()
_cache = {}


class ModelUnavailable(RuntimeError):
    pass


def _artifact_dir():
    return os.getenv("F1LAB_MODEL_DIR", ARTIFACT_DIR)


# Version names become file names: no separators, no "..", nothing else.
_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")


def _version(directory):
    pinned = os.getenv("F1LAB_MODEL_VERSION")
    if pinned:
        version = pinned.strip()
    else:
        latest = os.path.join(directory, "LATEST")
        if not os.path.exists(latest):
            raise ModelUnavailable("No trained model is installed yet. Run `python -m ml.train` "
                                   "(see docs/ML_EVALUATION.md).")
        with open(latest, encoding="utf-8") as f:
            version = f.read().strip()
    if not _VERSION_RE.match(version) or ".." in version:
        raise ModelUnavailable("The configured model version name is not valid.")
    return version


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_model():
    """Return (model, metadata) or raise ModelUnavailable."""
    directory = _artifact_dir()
    version = _version(directory)
    with _lock:
        if version in _cache:
            return _cache[version]
        model_path = os.path.join(directory, f"{version}.joblib")
        meta_path = os.path.join(directory, f"{version}.json")
        if not (os.path.exists(model_path) and os.path.exists(meta_path)):
            raise ModelUnavailable(f"Model artifact {version} is missing.")
        with open(meta_path, encoding="utf-8") as f:
            metadata = json.load(f)
        # joblib files are pickles: loading one runs code. Only artifacts
        # written by ml.train (operator-controlled directory, never a user
        # path) are loaded, and only if their bytes match the recorded hash.
        expected = metadata.get("artifactSha256")
        with open(model_path, "rb") as artifact:
            content = artifact.read()
        from config import IS_PRODUCTION
        trusted = os.getenv("F1LAB_MODEL_SHA256") or "4b4f5a68559d39df183f89e2d327699201940d5cfaa5ffe8b8104aaa82a546ab"
        if not expected or hashlib.sha256(content).hexdigest() != expected or (IS_PRODUCTION and expected != trusted):
            raise ModelUnavailable(f"Model artifact {version} failed its integrity check; it was not loaded.")
        bundle = joblib.load(io.BytesIO(content))
        if bundle.get("schemaVersion") != SCHEMA_VERSION or bundle.get("features") != FEATURES:
            raise ModelUnavailable(f"Model {version} was trained with a different feature schema; retrain it.")
        _cache.clear()
        _cache[version] = (bundle["model"], metadata)
        log.info("Loaded model %s", version)
        return _cache[version]


def clear_cache():
    with _lock:
        _cache.clear()
