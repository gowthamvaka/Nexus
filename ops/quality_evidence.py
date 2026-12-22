"""Summarize JUnit reports without copying test output or failure details."""

import argparse
import json
from pathlib import Path
from xml.etree import ElementTree


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("reports", type=Path, nargs="+")
    args = parser.parse_args()
    result = {}
    for report in args.reports:
        if not report.exists():
            continue
        cases = list(ElementTree.parse(report).iter("testcase"))
        result[report.name] = {
            "tests": len(cases),
            "failed": sum(
                c.find("failure") is not None or c.find("error") is not None
                for c in cases
            ),
            "skipped": sum(c.find("skipped") is not None for c in cases),
            "seconds": round(sum(float(c.get("time", "0")) for c in cases), 2),
        }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
