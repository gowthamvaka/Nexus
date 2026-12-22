"""Check encrypted backup freshness without decrypting or deleting archives."""

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import tempfile


def inspect(directory, max_age_hours, now=None):
    now = now or datetime.now(timezone.utc)
    if not math.isfinite(max_age_hours) or max_age_hours <= 0:
        raise ValueError("Maximum age must be positive")
    directory = Path(directory)
    candidates = []
    for path in directory.glob("nexus-*.dump.age"):
        if path.is_file():
            candidates.append((path.stat().st_mtime, path))
    if not candidates:
        return {"healthy": False, "reason": "no encrypted backups"}
    modified, path = max(candidates)
    age_hours = (now.timestamp() - modified) / 3600
    with path.open("rb") as archive:
        header_ok = archive.read(22).startswith(b"age-encryption.org/v1\n")
    healthy = header_ok and 0 <= age_hours <= max_age_hours
    return {
        "healthy": healthy,
        "archive": path.name,
        "age_hours": round(age_hours, 3),
        "header_valid": header_ok,
    }


def write_metrics(path, result, now=None):
    """Publish atomically for the node exporter textfile collector."""
    now = now or datetime.now(timezone.utc)
    path = Path(path)
    contents = (
        "# TYPE nexus_backup_healthy gauge\n"
        f"nexus_backup_healthy {int(result['healthy'])}\n"
        "# TYPE nexus_backup_check_timestamp_seconds gauge\n"
        f"nexus_backup_check_timestamp_seconds {now.timestamp()}\n"
    )
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="ascii", dir=path.parent, delete=False
    ) as temp:
        temporary = Path(temp.name)
        try:
            temp.write(contents)
            temp.flush()
            os.chmod(temporary, 0o644)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--max-age-hours", type=float, required=True)
    parser.add_argument("--prometheus-file", type=Path)
    args = parser.parse_args()
    result = inspect(args.directory, args.max_age_hours)
    if args.prometheus_file:
        write_metrics(args.prometheus_file, result)
    print(json.dumps(result))
    raise SystemExit(0 if result["healthy"] else 1)


if __name__ == "__main__":
    main()
