"""TrialScope Delaware v2 — FastAPI Application Entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.config import settings
from app.services.retriever import retriever


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Warm up the hybrid search index once on startup
    if settings.DB_PATH.exists():
        retriever.ensure_loaded()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Delaware Oncology Clinical Trial Navigator powered by Hybrid RRF Retrieval "
        "(SQLite FTS5 BM25 + Sparse TF-IDF + Dense LSA), Eligibility Pre-Screening, "
        "openFDA Drug Safety, and NCI/CDC Delaware Cancer Epidemiology."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

# Serve built React frontend when deployed as a single free container (e.g. HF Spaces / Render)
DIST_DIR = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if DIST_DIR.exists():
    assets_dir = DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = DIST_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(DIST_DIR / "index.html"))
