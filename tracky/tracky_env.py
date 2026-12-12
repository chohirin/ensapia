"""Load a local .env without shell evaluation. Host environment takes precedence."""

import os
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def load_env():
    path = Path(os.environ.get("TRACKY_ENV_FILE", root / ".env"))
    if path.is_file():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if not sep or not key.isidentifier():
                raise ValueError(f".env line {number}: expected NAME=value")
            os.environ.setdefault(key, value)
