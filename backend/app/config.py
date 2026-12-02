"""Application configuration and filesystem locations."""

from __future__ import annotations

import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
REPO_ROOT = BACKEND_DIR.parent

# Where the bundled example datasets live (the five CSVs supplied with the project).
BUNDLED_DATA_DIR = Path(os.environ.get("MF_BUNDLED_DATA_DIR", REPO_ROOT))

# Temporary working data. Everything here can be deleted safely between runs.
STORAGE_DIR = Path(os.environ.get("MF_STORAGE_DIR", BACKEND_DIR / "storage"))
UPLOAD_DIR = STORAGE_DIR / "sessions"
JOB_DIR = STORAGE_DIR / "jobs"

FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"

MAX_FILE_SIZE_MB = int(os.environ.get("MF_MAX_FILE_SIZE_MB", "300"))
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024
MAX_FILES_PER_UPLOAD = 5
SESSION_TTL_HOURS = int(os.environ.get("MF_SESSION_TTL_HOURS", "24"))

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}

CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]

BUNDLED_FILES = {
    "transactions": "transactions.csv",
    "events": "events.csv",
    "campaigns": "campaigns.csv",
    "products": "products.csv",
    "customers": "customers.csv",
}

# Supported forecasting frequencies.
FREQUENCIES = {
    "D": {
        "label": "Daily",
        "horizons": [7, 14, 30, 90],
        "season_length": 7,
        "min_points": 28,
    },
    "W": {
        "label": "Weekly",
        "horizons": [4, 8, 12, 26],
        "season_length": 52,
        "min_points": 24,
    },
    "M": {
        "label": "Monthly",
        "horizons": [3, 6, 12, 24],
        "season_length": 12,
        "min_points": 18,
    },
}

DEFAULT_HORIZON = {"D": 30, "W": 8, "M": 6}
