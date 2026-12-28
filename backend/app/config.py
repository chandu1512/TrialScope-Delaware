"""Central configuration for TrialScope Delaware v2 (100% free-tier compatible)."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_ROOT.parent

# Load .env from backend/ or repo root if present
load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(BACKEND_ROOT / ".env")


class Settings:
    APP_NAME: str = "TrialScope Delaware API"
    APP_VERSION: str = "2.0.0"

    DATA_DIR: Path = BACKEND_ROOT / "data"
    DB_PATH: Path = Path(os.getenv("DATABASE_PATH", str(DATA_DIR / "trialscope.db")))
    VECTOR_INDEX_DIR: Path = Path(
        os.getenv("VECTOR_INDEX_DIR", str(DATA_DIR / "vector_index"))
    )
    EVAL_RESULTS_PATH: Path = BACKEND_ROOT / "evals" / "latest_results.json"

    # Free-tier LLM chain (all optional; falls back to grounded extractive synthesis)
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "").strip()
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()

    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

    CORS_ORIGINS: list[str] = [
        o.strip()
        for o in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173",
        ).split(",")
        if o.strip()
    ]

    DEFAULT_TOP_K: int = 8
    MAX_QUESTION_LEN: int = 1200


settings = Settings()
