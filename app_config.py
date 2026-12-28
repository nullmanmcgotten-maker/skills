"""Shared project paths and environment loading.

The application reads credentials from the project .env file.  Set SECFLOW_HOME
only when the database and generated run artifacts should live somewhere else.
"""

import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env")

BASE = Path(os.environ.get("SECFLOW_HOME", str(PROJECT_DIR))).expanduser().resolve()
load_dotenv(BASE / ".env")


def ensure_directories() -> None:
    """Create the writable data directories used by the agent and bot."""
    for directory in (BASE, BASE / "runs", BASE / "skills", BASE / "inputs"):
        directory.mkdir(parents=True, exist_ok=True)


def resource_path(filename: str) -> Path:
    """Find an application resource in either the data dir or project dir."""
    candidates = (
        BASE / "skills" / filename,
        PROJECT_DIR / "skills" / filename,
        BASE / filename,
        PROJECT_DIR / filename,
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"Required resource not found: {filename}")


def input_path(filename: str) -> Path | None:
    """Return an optional mandate/exclusion input without creating it."""
    for candidate in (BASE / "inputs" / filename, PROJECT_DIR / "inputs" / filename):
        if candidate.is_file():
            return candidate
    return None
