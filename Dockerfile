# Single-container production Dockerfile (100% Free-Tier Ready)
# Works out of the box on Hugging Face Spaces (Docker, 16GB RAM free) and Render Free Tier.

FROM node:22-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ ./backend/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

# Build unified SQLite FTS5 + Hybrid Vector DB if data is present and DB not pre-built
WORKDIR /app/backend
RUN if [ ! -f data/trialscope.db ] && [ -d data/raw_trials ]; then python scripts/build_database.py; fi

EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
