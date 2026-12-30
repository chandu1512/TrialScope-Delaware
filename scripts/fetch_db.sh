#!/usr/bin/env bash
set -euo pipefail

# Download the latest validated TrialScope SQLite snapshot from GitHub Releases
# during Vercel build so we do NOT commit 50 MB database blobs to git daily.

RELEASE_TAG="${DB_RELEASE_TAG:-db-latest}"
REPO="${DB_RELEASE_REPO:-chandu1512/TrialScope-Delaware}"
OUT_DIR="backend/data/vercel_db"
OUT_GZ="${OUT_DIR}/trialscope.db.gz"
OUT_MANIFEST="${OUT_DIR}/db_manifest.json"
BASE_URL="${DB_RELEASE_BASE_URL:-https://github.com/${REPO}/releases/download/${RELEASE_TAG}}"

mkdir -p "${OUT_DIR}"
TMP_GZ="${OUT_GZ}.download"
TMP_MANIFEST="${OUT_MANIFEST}.download"
trap 'rm -f "${TMP_GZ}" "${TMP_MANIFEST}"' EXIT

echo "[fetch_db] Attempting download from ${BASE_URL}/trialscope.db.gz ..."
if ! curl -fsSL --retry 3 --retry-delay 2 --max-time 90 "${BASE_URL}/trialscope.db.gz" -o "${TMP_GZ}"; then
  echo "[fetch_db] WARN: Release download failed; keeping fallback snapshot if present."
  if [[ -s "${OUT_GZ}" ]]; then
    echo "[fetch_db] Using fallback ${OUT_GZ} ($(du -h "${OUT_GZ}" | cut -f1))."
    exit 0
  fi
  echo "[fetch_db] ERROR: No fallback database found at ${OUT_GZ}." >&2
  exit 1
fi

if ! gzip -t "${TMP_GZ}"; then
  echo "[fetch_db] ERROR: Downloaded trialscope.db.gz failed gzip integrity check." >&2
  exit 1
fi

if curl -fsSL --retry 2 --max-time 20 "${BASE_URL}/db_manifest.json" -o "${TMP_MANIFEST}"; then
  EXPECTED_SHA="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("sha256",""))' "${TMP_MANIFEST}" 2>/dev/null || true)"
  if [[ -n "${EXPECTED_SHA}" ]]; then
    ACTUAL_SHA="$(sha256sum "${TMP_GZ}" | awk '{print $1}')"
    if [[ "${ACTUAL_SHA}" != "${EXPECTED_SHA}" ]]; then
      echo "[fetch_db] ERROR: SHA-256 mismatch (expected ${EXPECTED_SHA}, got ${ACTUAL_SHA})." >&2
      exit 1
    fi
    echo "[fetch_db] Verified sha256=${ACTUAL_SHA:0:12}..."
  fi
  mv -f "${TMP_MANIFEST}" "${OUT_MANIFEST}"
fi

mv -f "${TMP_GZ}" "${OUT_GZ}"
echo "[fetch_db] Installed ${OUT_GZ} ($(du -h "${OUT_GZ}" | cut -f1)) from release '${RELEASE_TAG}'."
