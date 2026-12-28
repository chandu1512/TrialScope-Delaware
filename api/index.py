"""Vercel Serverless FastAPI entrypoint for TrialScope Delaware.

Decompresses the compact SQLite FTS5 database (48.6 MB gz) into /tmp once per
cold start, then exposes the full FastAPI application.
"""

from __future__ import annotations

import gzip
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
GZ_DB = BACKEND_DIR / "data" / "vercel_db" / "trialscope.db.gz"
TMP_DB = Path("/tmp/trialscope.db")

if GZ_DB.exists() and not os.getenv("DATABASE_PATH"):
    if not TMP_DB.exists() or TMP_DB.stat().st_size == 0:
        tmp_partial = Path("/tmp/trialscope.db.part")
        with gzip.open(GZ_DB, "rb") as f_in, open(tmp_partial, "wb") as f_out:
            shutil.copyfileobj(f_in, f_out, length=1024 * 1024)
        tmp_partial.replace(TMP_DB)
    os.environ["DATABASE_PATH"] = str(TMP_DB)

os.environ.setdefault("CORS_ORIGINS", "*")
sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402, F401
