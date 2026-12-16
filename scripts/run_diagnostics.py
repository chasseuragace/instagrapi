"""Private, per-process diagnostics for the local scraper UI."""

from __future__ import annotations

import json
import logging
import re
import traceback
from pathlib import Path
from typing import Any


SECRET_PATTERN = re.compile(
    r"(?i)(x-goog-api-key|authorization|(?:api[_ -]?key)|token|secret)(\s*[:=]\s*)([^\s,;]+)"
)
BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
QUERY_PATTERN = re.compile(r"([?&][^=&#]+)=([^&#]*)")
API_TOKEN_PATTERN = re.compile(r"\b(?:AIza[0-9A-Za-z_-]{20,}|gsk_[0-9A-Za-z]{20,}|sk-[0-9A-Za-z_-]{20,})\b")


def redact_diagnostic(value: Any) -> Any:
    if isinstance(value, str):
        value = SECRET_PATTERN.sub(r"\1\2[redacted]", value)
        value = BEARER_PATTERN.sub("Bearer [redacted]", value)
        value = API_TOKEN_PATTERN.sub("[redacted-api-token]", value)
        return QUERY_PATTERN.sub(r"\1=[redacted]", value)
    if isinstance(value, dict):
        return {str(key): redact_diagnostic(item) for key, item in value.items()
                if str(key).lower() not in {"authorization", "x-goog-api-key", "api_key", "apikey"}}
    if isinstance(value, (list, tuple)):
        return [redact_diagnostic(item) for item in value]
    return value


def log_event(logger: logging.Logger, event: str, **details: Any) -> None:
    payload = redact_diagnostic(details)
    logger.info("%s %s", event, json.dumps(payload, ensure_ascii=False, default=str))


def log_exception(logger: logging.Logger, event: str, error: BaseException) -> None:
    details = {
        "type": type(error).__name__,
        "message": str(error),
        "traceback": "".join(traceback.format_exception(type(error), error, error.__traceback__)),
    }
    logger.error("%s %s", event, json.dumps(redact_diagnostic(details), ensure_ascii=False))


def configure_run_log(output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "scraper-run.log"
    handler = logging.FileHandler(path, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    setattr(handler, "_scraper_run_log", True)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for target in (root, logging.getLogger("uvicorn.error"), logging.getLogger("uvicorn.access")):
        for existing in tuple(target.handlers):
            if getattr(existing, "_scraper_run_log", False):
                target.removeHandler(existing)
                existing.close()
        target.addHandler(handler)
        target.setLevel(logging.INFO)
    return path
