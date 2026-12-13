#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if [[ ! -x .venv/bin/python ]] || ! .venv/bin/python -I -c 'import fastapi, instagrapi, jinja2, uvicorn; from fastapi.sse import EventSourceResponse' >/dev/null 2>&1; then
  cat >&2 <<'EOF'
Scraper UI dependencies are missing or the virtual environment needs to be refreshed.
Run these commands from the insta_scrape directory:
  uv venv --python 3.11 .venv --allow-existing
  uv pip install --python .venv/bin/python -e . -r local_catalogue_ui/requirements.txt
EOF
  exit 1
fi

.venv/bin/python - <<'PY'
import os
from urllib.parse import urlsplit

from scripts.prepare_instagram_profile_import import load_curation_env

load_curation_env()
endpoint = urlsplit(os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1").strip())
if endpoint.scheme not in {"http", "https"} or not endpoint.hostname:
    raise SystemExit("Set LLM_BASE_URL to a valid HTTP or HTTPS endpoint in scripts/instagram-import.env.")
if not any(model.strip() for model in os.getenv("LLM_MODELS", "").split(",")):
    raise SystemExit("Set LLM_MODELS in scripts/instagram-import.env. See scripts/instagram-import.env.example.")
key = os.getenv("LLM_API_KEY", "").strip()
if endpoint.hostname in {"groq.com", "api.groq.com"} and key in {"", "replace-with-provider-key"}:
    raise SystemExit("Set LLM_API_KEY in scripts/instagram-import.env to use Groq.")
PY

exec .venv/bin/python -m local_catalogue_ui --port "${SCRAPER_UI_PORT:-8765}"
