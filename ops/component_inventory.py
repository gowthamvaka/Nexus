"""Write an inventory of installed Python and locked npm dependencies."""

import json
from importlib.metadata import distributions
from pathlib import Path
import re


def main():
    root = Path(__file__).resolve().parents[1]

    def normalize(name):
        return re.sub(r"[-_.]+", "-", name).lower()

    locked = {
        normalize(name)
        for name in re.findall(
            r"^([A-Za-z0-9_.-]+)==",
            (root / "backend/requirements.lock").read_text(),
            re.M,
        )
    }
    python = []
    for dist in distributions():
        metadata = dist.metadata
        if normalize(metadata["Name"]) not in locked:
            continue
        python.append(
            {
                "name": metadata["Name"],
                "version": dist.version,
                "license": metadata.get("License-Expression")
                or metadata.get("License")
                or "UNKNOWN",
            }
        )
    lock = json.loads((root / "frontend/package-lock.json").read_text(encoding="utf-8"))
    npm = [
        {
            "path": path,
            "version": item.get("version"),
            "license": item.get("license", "UNKNOWN"),
        }
        for path, item in lock["packages"].items()
        if path
    ]
    print(
        json.dumps(
            {"python": sorted(python, key=lambda p: p["name"].lower()), "npm": npm},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
