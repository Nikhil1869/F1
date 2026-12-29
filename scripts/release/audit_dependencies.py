"""Run the dependency audit and report the single runtime-mitigated finding."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADVISORY = "CVE-2026-137940"


def evaluate(dependencies):
    failures = []
    mitigated = []
    for package in dependencies:
        name = package["name"]
        version = package.get("version", "")
        if package.get("skip_reason"):
            failures.append(f"{name}: audit skipped")
            continue
        for finding in package["vulns"]:
            advisory = finding["id"]
            record = f"{name} {version}: {advisory}"
            ids = (advisory, *(finding.get("aliases") or ()))
            if name.lower() == "pillow" and version == "13.0.0" and ADVISORY in ids:
                mitigated.append(record)
            else:
                failures.append(record)
    return failures, mitigated


def main():
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip_audit",
            "-r",
            "requirements-dev.txt",
            "--format",
            "json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        data = json.loads(result.stdout)
        dependencies = data["dependencies"]
        if (
            not isinstance(dependencies, list)
            or not dependencies
            or result.returncode not in (0, 1)
        ):
            raise ValueError
        failures, mitigated = evaluate(dependencies)
        if result.returncode == 1 and not (failures or mitigated):
            raise ValueError
    except (TypeError, ValueError, KeyError):
        raise SystemExit("pip-audit failed to produce a complete report.") from None

    for record in mitigated:
        print(f"Runtime-mitigated dependency finding: {record}.")
    for record in failures:
        print(f"Unresolved dependency finding: {record}.", file=sys.stderr)
    if failures:
        raise SystemExit(1)
    print("No unmitigated findings in the dependency audit.")


if __name__ == "__main__":
    main()
