"""Build the static Meridian Credit frontend with its Render API URL."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
from urllib.parse import urlsplit


FRONTEND_DIR = Path(__file__).resolve().parent
DIST_DIR = FRONTEND_DIR / "dist"


def build() -> None:
    backend_url = os.environ.get("MERIDIAN_BACKEND_URL", "").strip().rstrip("/")
    parsed_url = urlsplit(backend_url)
    if parsed_url.scheme != "https" or not parsed_url.netloc or parsed_url.path:
        raise RuntimeError(
            "MERIDIAN_BACKEND_URL must be the HTTPS URL of the deployed Meridian Credit API."
        )

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    shutil.copytree(
        FRONTEND_DIR,
        DIST_DIR,
        ignore=shutil.ignore_patterns("build.py", "dist", "__pycache__", "*.pyc"),
    )
    (DIST_DIR / "runtime-config.js").write_text(
        f"window.__MERIDIAN_BACKEND_URL__ = {json.dumps(backend_url)};\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    build()
