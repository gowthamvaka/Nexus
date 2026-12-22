"""Read deployment secrets from environment variables or mounted files."""

import os
from pathlib import Path


def setting(name, required=True):
    value = os.getenv(name, "")
    filename = os.getenv(name + "_FILE", "")
    if value and filename:
        raise RuntimeError(f"Set only {name} or {name}_FILE")
    if filename:
        value = Path(filename).read_text(encoding="utf-8").rstrip("\r\n")
    if required and not value:
        raise RuntimeError(f"Set {name} or {name}_FILE")
    return value
