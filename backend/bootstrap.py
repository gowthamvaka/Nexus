"""Create local Compose credentials exactly once."""

from pathlib import Path
from secrets import token_hex


def main():
    path = Path(".env")
    with path.open("x", encoding="utf8", newline="\n") as output:
        for name in ("POSTGRES_PASSWORD", "APP_PASSWORD", "OPERATOR_TOKEN"):
            output.write(f"{name}={token_hex(32)}\n")
    print("Created .env. Keep this file private.")


if __name__ == "__main__":
    main()
