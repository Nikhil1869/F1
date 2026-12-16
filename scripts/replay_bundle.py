"""Prepare an operator-owned replay bundle or verify and install one at build time."""

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import requests

from scripts.prepare_replay_archive import SEASON_COUNTS

ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = os.environ.get("F1LAB_CACHE_DIR", ROOT / "fastf1_cache")
PRECOMPUTED_DIR = os.environ.get("F1LAB_PRECOMPUTED_DIR", ROOT / "precomputed")

FULL = ((2022, 1), (2023, 1), (2024, 1), (2024, 5), (2024, 8), (2024, 16), (2025, 24))
NOTICES = ("Bacinger.txt", "TracingInsights-2020.txt", "TracingInsights-2025.txt")
MAX_BYTES = 96 * 1024 * 1024


def members():
    for y, count in SEASON_COUNTS.items():
        yield f"lap_replays/{y}.json"
        for rnd in range(1, count + 1):
            yield f"lap_replays/{y}-{rnd}.json"
    for notice in NOTICES:
        yield "lap_replays/" + notice
    for y, rnd in FULL:
        for chunk in (0, 1):
            yield f"packed/replay_v4_{y}_{rnd}_R_sr5-{chunk}.json.gz"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pack(path):
    # Only use locally prepared data. Never initiate a provider download.
    os.environ.update(ACCOUNTS_ENABLED="false", PREWARM_ON_START="false")
    from app import app

    for y, rnd in FULL:
        if not (
            Path(CACHE_DIR) / "replay_cache" / f"replay_v4_{y}_{rnd}_R_sr5.json"
        ).is_file():
            raise ValueError(f"Missing telemetry for {y} R{rnd}")
    with ZipFile(path, "w") as archive:
        for name in members():
            if name.startswith("lap_replays/"):
                archive.write(
                    Path(PRECOMPUTED_DIR) / name, name, compress_type=ZIP_DEFLATED
                )
        client = app.test_client()
        for y, rnd in FULL:
            for chunk in (0, 1):
                response = client.get(
                    f"/api/replay/telemetry?year={y}&round={rnd}&sample_rate=5&chunk={chunk}",
                    headers={"Accept-Encoding": "gzip"},
                )
                if (
                    response.status_code != 200
                    or response.headers.get("Content-Encoding") != "gzip"
                ):
                    raise ValueError(f"Missing chunk for {y} R{rnd}")
                archive.writestr(
                    f"packed/replay_v4_{y}_{rnd}_R_sr5-{chunk}.json.gz",
                    response.data,
                    compress_type=ZIP_STORED,
                )
    print("Bundle SHA256", digest(path), "bytes", path.stat().st_size)


def install(path, expected):
    if path.stat().st_size > MAX_BYTES or digest(path) != expected:
        raise ValueError("Bundle size or digest mismatch")
    target = Path(PRECOMPUTED_DIR)
    target.mkdir(parents=True, exist_ok=True)
    with ZipFile(path) as archive, tempfile.TemporaryDirectory(dir=target) as tmp:
        if sorted(archive.namelist()) != sorted(members()):
            raise ValueError("Incomplete or unexpected bundle contents")
        root = Path(tmp)
        for name in members():
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if archive.getinfo(name).file_size > 4 * 1024 * 1024:
                raise ValueError("Oversized archive member")
            dest.write_bytes(archive.read(name))
        validate(root)
        for name in members():
            (target / name).parent.mkdir(exist_ok=True)
            os.replace(root / name, target / name)
    print("Verified and installed 275 timing replays and seven full telemetry replays")


def validate(root):
    import gzip

    for y, count in SEASON_COUNTS.items():
        index = json.loads((root / f"lap_replays/{y}.json").read_bytes())
        if len(index) != count:
            raise ValueError("Season count mismatch")
        for rnd, event in enumerate(index, 1):
            data = json.loads((root / f"lap_replays/{y}-{rnd}.json").read_bytes())
            winner = [
                code for code, car in data["drivers"].items() if car["position"] == 1
            ]
            if (
                event["year"] != y
                or event["round"] != rnd
                or data["version"] != 1
                or not data["track"]
                or any(data[k] != v for k, v in event.items())
                or len(winner) != 1
                or len(data["drivers"][winner[0]]["spans"]) != event["totalLaps"]
            ):
                raise ValueError(f"Bad timing {y}/{rnd}")
            if (y, rnd) not in FULL:
                continue
            offset = 0
            for chunk in (0, 1):
                with gzip.open(
                    root / f"packed/replay_v4_{y}_{rnd}_R_sr5-{chunk}.json.gz"
                ) as stream:
                    block = json.loads(stream.read(12 * 1024 * 1024))
                if (
                    block["chunkIndex"] != chunk
                    or block["totalChunks"] != 2
                    or block["startFrame"] != offset
                    or not block["frames"]
                    or block["fidelity"] != "full_telemetry"
                ):
                    raise ValueError("Bad telemetry block")
                if chunk == 0 and (
                    block["drivers"][winner[0]]["position"] != 1
                    or block["totalLaps"] != event["totalLaps"]
                ):
                    raise ValueError("Classification mismatch")
                offset += len(block["frames"])
            if (
                offset != block["totalFrames"]
                or block["frames"][-1]["lap"] != event["totalLaps"]
            ):
                raise ValueError("Incomplete telemetry")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", type=Path)
    parser.add_argument("--install", type=Path)
    args = parser.parse_args()
    if args.pack:
        pack(args.pack)
        return
    expected = os.environ["REPLAY_BUNDLE_SHA256"]
    if args.install:
        install(args.install, expected)
        return
    url = os.environ["REPLAY_BUNDLE_URL"]
    if urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
        raise ValueError("An HTTPS replay bundle URL is required")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "archive.zip"
        try:
            with requests.get(
                url, stream=True, timeout=(10, 90), allow_redirects=False
            ) as response:
                if response.status_code != 200:
                    raise ValueError("Bundle download failed")
                with path.open("wb") as stream:
                    for chunk in response.iter_content(65536):
                        if stream.tell() + len(chunk) > MAX_BYTES:
                            raise ValueError("Oversized bundle")
                        stream.write(chunk)
        except requests.RequestException:
            raise SystemExit("Could not download replay bundle") from None
        install(path, expected)


if __name__ == "__main__":
    main()
