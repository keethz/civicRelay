"""CivicRelay backend package.

Loads backend/.env (if present) into os.environ before any submodule reads its
config, so WATSONX_* and other settings can live in a local, git-ignored file.
Real environment variables always win over values in the file.
"""
import os
from pathlib import Path

_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
if _ENV_FILE.exists():
    for _line in _ENV_FILE.read_text().splitlines():
        _line = _line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _key, _val = _line.split("=", 1)
        os.environ.setdefault(_key.strip(), _val.strip().strip('"').strip("'"))
