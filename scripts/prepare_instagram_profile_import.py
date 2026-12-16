#!/usr/bin/env python3
"""Curate an instagrapi profile export and create a draft catalogue ZIP.

LLM calls are batched and used only to interpret product captions. Code handles
source-file validation, explicit/default pricing, grouping, and ZIP generation.
"""

from __future__ import annotations

import argparse
import json
import hashlib
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Protocol

try:
    from scripts.run_diagnostics import log_event, log_exception
except ModuleNotFoundError:  # Running this file directly puts scripts/ on sys.path.
    from run_diagnostics import log_event, log_exception


WORKSPACE = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_SOURCE = WORKSPACE / "downloads"
DEFAULT_PRICE = 1_000
DEFAULT_STOCK = 0
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_ZIP_BYTES = 500 * 1024 * 1024
MAX_FILES = 2_000
SIZE_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL", "FREE SIZE", "ONE SIZE"]
PRICE_PATTERN = re.compile(
    r"(?i)(?:price\s*:?\s*(?:(?:rs\.?|npr|₹)\s*)?|(?:rs\.?|npr|₹)\s*)([0-9][0-9,]*)"
)
PRODUCT_HINTS = re.compile(
    r"(?i)\b(hoodie|sweatshirt|t-?shirt|tee|shirt|jacket|coat|pants|trouser|jeans|shorts|cap|hat|shoe|sneaker|bag)\b"
)
PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)")
EMAIL = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b")
Progress = Callable[[str, int | None, int | None], None]
logger = logging.getLogger(__name__)


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key.strip()):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def safe_slug(value: str, fallback: str = "product") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:80].strip("-") or fallback


def clean_text(value: Any, limit: int = 240) -> str:
    if not isinstance(value, str):
        return ""
    value = re.sub(r"\s+", " ", value).strip()
    return value[:limit]


def caption_price(caption: str) -> int | None:
    for line in caption.splitlines():
        matches = list(PRICE_PATTERN.finditer(line))
        for match in matches:
            amount = int(match.group(1).replace(",", ""))
            if amount > 0:
                return amount
    return None


def image_extension(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def readable_images(post: dict[str, Any], source: Path) -> list[Path]:
    files = post.get("files", [])
    if not isinstance(files, list):
        return []
    found = []
    for item in files:
        if not isinstance(item, str):
            continue
        path = Path(item)
        if not path.is_absolute():
            path = source / path
        elif not path.exists():
            # Profile manifests may retain absolute paths from before the
            # downloads folder was moved. Rebase only the suffix after the
            # current source directory name, then validate it stays in source.
            try:
                source_part = path.parts.index(source.name)
            except ValueError:
                continue
            path = source.joinpath(*path.parts[source_part + 1 :])
        try:
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(source) or not resolved.is_file():
                continue
            if resolved.stat().st_size > MAX_IMAGE_BYTES:
                continue
            with resolved.open("rb") as file:
                extension = image_extension(file.read(12))
        except OSError:
            continue
        if extension is not None:
            found.append(resolved)
    return found


def post_record(post: Any, index: int, source: Path) -> dict[str, Any]:
    if not isinstance(post, dict):
        post = {}
    caption = post.get("caption") if isinstance(post.get("caption"), str) else ""
    post_id = clean_text(str(post.get("pk") or post.get("id") or f"post-{index + 1}"), 100)
    shortcode = clean_text(str(post.get("shortcode") or post_id), 80)
    images = readable_images(post, source)
    return {
        "id": post_id,
        "shortcode": shortcode,
        "caption": caption,
        "price": caption_price(caption),
        "media_type": post.get("media_type"),
        "images": images,
    }


def redact_caption(caption: str) -> str:
    return EMAIL.sub("[email removed]", PHONE.sub("[phone removed]", caption))[:3_500]


def deterministic_interpretation(record: dict[str, Any]) -> dict[str, Any]:
    """Used only for --dry-run diagnostics; it never produces an import ZIP."""
    caption = record["caption"]
    match = PRODUCT_HINTS.search(caption)
    return {
        "id": record["id"],
        "is_product": match is not None,
        "group_key": safe_slug(match.group(0)) if match else "",
        "name": clean_text(caption.splitlines()[0] if caption else ""),
        "category": "Hoodies & Sweatshirts" if match and re.search(r"(?i)hoodie|sweatshirt", caption) else "Clothing",
        "description": "",
        "colors": [],
        "sizes": [],
        "confidence": None,
        "evidence": [],
        "interpretation_mode": "dry-run hint only; use LLM curation before import",
    }


def model_request_url(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    if not base.endswith("/v1"):
        base += "/v1"
    return base + "/chat/completions"


def parse_reset_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
        return max(0.0, seconds) if isfinite(seconds) else None
    except ValueError:
        pass
    duration = value.strip().lower()
    part_pattern = r"(\d+(?:\.\d+)?)(ms|h|m|s)"
    if not re.fullmatch(f"(?:{part_pattern})+", duration):
        return None
    parts = re.findall(part_pattern, duration)
    factors = {"h": 3_600, "m": 60, "s": 1, "ms": 0.001}
    return sum(float(amount) * factors[unit] for amount, unit in parts)


def header_integer(headers: Any, name: str) -> int | None:
    try:
        value = headers.get(name)
        return int(value) if value is not None else None
    except (TypeError, ValueError, AttributeError):
        return None


class StructuredFallback(Protocol):
    name: str

    def complete(self, model: str, prompt: str, system_prompt: str) -> dict[str, Any]: ...


class GeminiStructuredFallback:
    """Gemini's native generateContent adapter for structured catalogue output."""

    name = "Gemini"

    def __init__(self, api_key: str, base_url: str):
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")

    def complete(self, model: str, prompt: str, system_prompt: str) -> dict[str, Any]:
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not configured")
        model_name = model.removeprefix("models/")
        url = f"{self.base_url}/models/{urllib.parse.quote(model_name, safe='')}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 4096,
                "responseMimeType": "application/json",
            },
        }
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(url, data=body, headers={
            "Content-Type": "application/json",
            "User-Agent": "InstagramProfileCatalogueImporter/1.0",
            "x-goog-api-key": self.api_key,
        }, method="POST")
        log_event(logger, "llm_request", provider=self.name, model=model, endpoint=url,
                  payload=payload, api_key_header_omitted=True)
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                raw_text = response.read().decode("utf-8")
                log_event(logger, "llm_response", provider=self.name, model=model,
                          status=response.status, body=raw_text[:200000])
        except urllib.error.HTTPError as error:
            body_text = error.read(200000).decode("utf-8", "replace")
            log_event(logger, "llm_response", provider=self.name, model=model,
                      status=error.code, body=body_text)
            log_exception(logger, "llm_request_failed", error)
            raise RuntimeError(f"Gemini HTTP {error.code}") from error
        except Exception as error:
            log_exception(logger, "llm_request_failed", error)
            raise
        raw = json.loads(raw_text)
        candidates = raw.get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        content = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        content = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", content.strip(), flags=re.I)
        parsed = json.loads(content)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
            raise ValueError("Gemini response must contain an items array")
        return parsed


class ModelRotator:
    def __init__(
        self, models: list[str], base_url: str, api_key: str, delay: float, retries: int,
        progress: Progress | None = None,
        fallback_provider: StructuredFallback | None = None,
        fallback_models: list[str] | None = None,
        run_id: str | None = None,
    ):
        self.models = models
        self.url = model_request_url(base_url)
        self.api_key = api_key
        self.delay = delay
        self.retries = retries
        self.call_count = 0
        self.next_call_at = 0.0
        self.next_model_index = 0
        self.progress = progress
        self.quotas: dict[str, dict[str, Any]] = {model: {} for model in models}
        self.fallback_provider = fallback_provider
        self.fallback_models = fallback_models or []
        self.run_id = run_id or "unknown"

    def _record_rate_limits(self, model: str, headers: Any, usage: dict[str, Any] | None = None) -> None:
        quota = self.quotas[model]
        now = time.monotonic()
        header_fields = {
            "limit_requests": "x-ratelimit-limit-requests",
            "remaining_requests": "x-ratelimit-remaining-requests",
            "limit_tokens": "x-ratelimit-limit-tokens",
            "remaining_tokens": "x-ratelimit-remaining-tokens",
        }
        for field, header_name in header_fields.items():
            value = header_integer(headers, header_name)
            if value is not None:
                quota[field] = value
        for kind, header_name in (("requests", "x-ratelimit-reset-requests"), ("tokens", "x-ratelimit-reset-tokens")):
            seconds = parse_reset_seconds(headers.get(header_name)) if hasattr(headers, "get") else None
            if seconds is not None:
                quota[f"reset_{kind}_seconds"] = seconds
                quota[f"reset_{kind}_at"] = now + seconds
        if usage:
            total = usage.get("total_tokens")
            if isinstance(total, int) and not isinstance(total, bool):
                quota["tokens_used"] = quota.get("tokens_used", 0) + total
            quota["calls"] = quota.get("calls", 0) + 1

    def _choose_model(self, prompt: str) -> str:
        estimated_tokens = (len(prompt) + len(SYSTEM_PROMPT) + 3) // 4 + 256
        while True:
            now = time.monotonic()
            blocked_until: list[float] = []
            all_daily_limited = True
            for offset in range(len(self.models)):
                index = (self.next_model_index + offset) % len(self.models)
                model = self.models[index]
                quota = self.quotas[model]
                for kind in ("requests", "tokens"):
                    reset_at = quota.get(f"reset_{kind}_at")
                    if reset_at is not None and reset_at <= now:
                        quota.pop(f"remaining_{kind}", None)
                        quota.pop(f"reset_{kind}_at", None)
                remaining_requests = quota.get("remaining_requests")
                request_reset = quota.get("reset_requests_at")
                if remaining_requests == 0:
                    if request_reset and request_reset > now:
                        blocked_until.append(request_reset)
                    continue
                if remaining_requests != 0:
                    all_daily_limited = False
                remaining_tokens = quota.get("remaining_tokens")
                token_reset = quota.get("reset_tokens_at")
                if remaining_tokens is not None and remaining_tokens < estimated_tokens:
                    if token_reset and token_reset > now:
                        blocked_until.append(token_reset)
                    continue
                ready_at = quota.get("retry_at", 0.0)
                if ready_at > now:
                    blocked_until.append(ready_at)
                    continue
                self.next_model_index = (index + 1) % len(self.models)
                return model

            if self.fallback_provider:
                raise RuntimeError("No primary Groq model is currently available within its quota.")
            if all_daily_limited:
                near_resets = [instant for instant in blocked_until if instant > now and instant - now <= 120]
                if near_resets:
                    wait = min(near_resets) - now
                    self._report_wait(wait)
                    time.sleep(wait)
                    continue
                raise RuntimeError("All configured models report no daily requests remaining; check Groq usage and reset times.")
            future = [instant for instant in blocked_until if instant > now]
            if not future:
                raise RuntimeError("Configured models report insufficient quota for this batch, and no reset time was provided.")
            wait = min(future) - now
            self._report_wait(wait)
            time.sleep(wait)

    def _report_wait(self, wait: float) -> None:
        message = f"Waiting {wait:.1f} seconds for a model rate limit to reset."
        if self.progress:
            self.progress(message, None, None)
        else:
            print(message)

    def print_rate_limit_summary(self) -> None:
        summaries = []
        for model, quota in self.quotas.items():
            if not quota:
                continue
            parts = []
            if "remaining_requests" in quota:
                label = "requests/day"
                limit = quota.get("limit_requests")
                parts.append(f"{quota['remaining_requests']}/{limit} {label} remaining" if limit else f"{quota['remaining_requests']} {label} remaining")
            if "remaining_tokens" in quota:
                limit = quota.get("limit_tokens")
                parts.append(f"{quota['remaining_tokens']}/{limit} tokens/min remaining" if limit else f"{quota['remaining_tokens']} tokens/min remaining")
            if quota.get("calls"):
                parts.append(f"{quota.get('tokens_used', 0)} tokens used in {quota['calls']} response(s)")
            if parts:
                summaries.append(f"{model}: " + ", ".join(parts))
        if summaries:
            print("Primary provider rate-limit status (latest response per model):")
            for summary in summaries:
                print(f"  {summary}")

    def complete(self, prompt: str) -> dict[str, Any]:
        last_error: Exception | None = None
        attempts_made = 0
        fallback_attempted = False
        for attempt in range(self.retries + 1):
            attempts_made += 1
            model: str | None = None
            try:
                model = self._choose_model(prompt)
                self.call_count += 1
                wait = self.next_call_at - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                if self.progress:
                    self.progress(f"Waiting for Groq model {model} · attempt {attempt + 1}/{self.retries + 1} · timeout 180 s", None, None)
                body = json.dumps({
                    "model": model,
                    "temperature": 1,
                    "max_completion_tokens": 4096,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                }).encode("utf-8")
                headers = {
                    "Content-Type": "application/json",
                    "User-Agent": "InstagramProfileCatalogueImporter/1.0",
                }
                if self.api_key:
                    headers["Authorization"] = f"Bearer {self.api_key}"
                request = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
                log_event(logger, "llm_request", run_id=self.run_id, provider="Groq", model=model,
                          endpoint=self.url, attempt=attempt + 1, timeout_seconds=180,
                          payload=json.loads(body), authorization_header_omitted=True)
                self.next_call_at = time.monotonic() + self.delay
                with urllib.request.urlopen(request, timeout=180) as response:
                    self._record_rate_limits(model, response.headers)
                    raw_text = response.read().decode("utf-8")
                    log_event(logger, "llm_response", run_id=self.run_id, provider="Groq", model=model,
                              status=response.status, body=raw_text[:200000],
                              rate_limit_headers={name: response.headers.get(name) for name in (
                                  "x-ratelimit-limit-requests", "x-ratelimit-remaining-requests",
                                  "x-ratelimit-reset-requests", "x-ratelimit-limit-tokens",
                                  "x-ratelimit-remaining-tokens", "x-ratelimit-reset-tokens")})
                    raw = json.loads(raw_text)
                content = raw["choices"][0]["message"]["content"]
                if isinstance(content, list):
                    content = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
                if not isinstance(content, str):
                    raise ValueError("model response content was not text")
                content = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", content.strip(), flags=re.I)
                parsed = json.loads(content)
                if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
                    raise ValueError("model response must contain an items array")
                self._record_rate_limits(model, {}, raw.get("usage") if isinstance(raw.get("usage"), dict) else None)
                print(f"Interpreted batch with Groq model {model}.")
                return {**parsed, "_provider": "Groq", "_model": model}
            except urllib.error.HTTPError as error:
                if self.progress:
                    self.progress(f"Groq returned HTTP {error.code} · attempt {attempt + 1}/{self.retries + 1}", None, None)
                if model is not None:
                    self._record_rate_limits(model, error.headers)
                try:
                    detail = error.read(200_000).decode("utf-8", "replace").strip()
                except OSError:
                    detail = ""
                log_event(logger, "llm_response", run_id=self.run_id, provider="Groq", model=model,
                          status=error.code, body=detail)
                last_error = RuntimeError(f"Groq HTTP {error.code}" + (f": {detail}" if detail else ""))
                if error.code not in {408, 409, 429, 500, 502, 503, 504} or attempt == self.retries:
                    break
                retry_after = error.headers.get("Retry-After") if error.headers else None
                retry_seconds = parse_reset_seconds(retry_after) if error.headers else None
                if retry_seconds is not None and model is not None:
                    self.quotas[model]["retry_at"] = time.monotonic() + retry_seconds
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError, RuntimeError) as error:
                last_error = error
                log_exception(logger, "groq_request_failed", error)
                if self.progress:
                    self.progress(f"Groq request failed ({type(error).__name__}) · attempt {attempt + 1}/{self.retries + 1}", None, None)
                if model is None or attempt == self.retries:
                    break
        if self.fallback_provider and self.fallback_models:
            fallback_attempted = True
            log_event(logger, "llm_fallback_selected", run_id=self.run_id, primary="Groq",
                      fallback="Gemini", models=self.fallback_models, reason=str(last_error))
            if self.progress:
                self.progress("Groq attempts exhausted. Switching to Gemini fallback…", None, None)
            for model in self.fallback_models:
                if self.progress:
                    self.progress(f"Waiting for Gemini model {model} · fallback after Groq failure", None, None)
                try:
                    parsed = self.fallback_provider.complete(model, prompt, SYSTEM_PROMPT)
                    if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
                        raise ValueError("Gemini response must contain an items array")
                    log_event(logger, "llm_fallback_succeeded", run_id=self.run_id, provider="Gemini",
                              model=model)
                    print(f"Interpreted batch with Gemini fallback model {model}.")
                    return {**parsed, "_provider": "Gemini fallback", "_model": model}
                except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError, RuntimeError) as error:
                    last_error = error
                    log_exception(logger, "gemini_fallback_failed", error)
                    if self.progress:
                        code = f" HTTP {error.code}" if isinstance(error, urllib.error.HTTPError) else ""
                        self.progress(f"Gemini fallback model {model} failed{code} · trying the next configured model", None, None)
        if fallback_attempted:
            raise RuntimeError(f"Groq retries and Gemini fallback failed: {last_error}")
        raise RuntimeError(f"LLM request failed after {attempts_made} attempt(s): {last_error}")


SYSTEM_PROMPT = """You are a careful product-catalogue assistant. Interpret the supplied Instagram captions only.
Return one JSON object: {"items":[...]} with exactly one item for every supplied post. Copy every id exactly as a JSON string; IDs are identifiers, never numbers. Do not omit any post, including non-products. Each item must contain:
id, is_product (boolean), group_key (short stable lowercase slug shared by posts for the same actual product),
name, category, description, colors (array), sizes (array), confidence (0..1), evidence (array of exact caption quotes).
Choose a concise, useful product category based on the post; do not assume a particular brand or country.
Exclude support/contact-only posts as products. Group color-specific posts for the same item together.
Use only facts supported by captions. Do not add prices, costs, discounts, materials, sizes, or stock. Never return a price field.
List a color or size only when it is explicitly supported by caption evidence. Preserve material weights and other stated facts accurately.
Keep descriptions concise. Quote evidence exactly. Return valid JSON only."""


class CurationFailure(RuntimeError):
    """A diagnostic safe to display without provider response content."""


def safe_failure(error: Exception) -> str:
    message = str(error)
    if "Gemini fallback failed" in message:
        match = re.search(r"HTTP (\d{3})", message)
        return f"Groq retries and Gemini fallback failed{f' with HTTP {match.group(1)}' if match else ''}."
    if "no daily requests remaining" in message:
        return "All configured models have exhausted their daily request quota."
    if "insufficient quota" in message:
        return "Configured models have insufficient token quota."
    match = re.search(r"HTTP (\d{3})", message)
    if match:
        return f"Model provider returned HTTP {match.group(1)}."
    if "LLM request failed after" in message:
        attempts = re.search(r"after (\d+) attempt", message)
        return f"Model request failed after {attempts.group(1) if attempts else 'multiple'} attempt(s)."
    return f"Model processing failed ({type(error).__name__})."


def interpret_batches(
    records: list[dict[str, Any]], rotator: ModelRotator, chunk_size: int,
    progress: Progress | None = None,
    checkpoint_dir: Path | None = None,
) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    total = (len(records) + chunk_size - 1) // chunk_size
    for start in range(0, len(records), chunk_size):
        batch = start // chunk_size + 1
        if progress:
            progress(f"Curating batch {batch} of {total}…", batch - 1, total)
        chunk = records[start : start + chunk_size]
        payload = [{
            "id": r["id"],
            "caption": redact_caption(r["caption"]),
            "image_count": len(r["images"]),
            "has_product_image": bool(r["images"]),
        } for r in chunk]
        prompt = json.dumps({"items": payload}, ensure_ascii=False)
        # Include all settings affecting suggestions, excluding credentials.
        fingerprint = hashlib.sha256(json.dumps({
            "prompt": prompt, "system": SYSTEM_PROMPT, "models": rotator.models,
            "endpoint": rotator.url, "version": 1,
        }, sort_keys=True).encode()).hexdigest()
        checkpoint = checkpoint_dir / f"{fingerprint}.json" if checkpoint_dir else None
        requested = {item["id"] for item in payload}
        batch_results: dict[str, dict[str, Any]] = {}
        if checkpoint and checkpoint.is_file():
            try:
                cached = json.loads(checkpoint.read_text(encoding="utf-8"))
                if isinstance(cached, dict):
                    batch_results = {k: v for k, v in cached.items() if k in requested and isinstance(v, dict)}
                    for value in batch_results.values():
                        value.setdefault("_llm_provider", "Saved checkpoint (provider unknown)")
                        value.setdefault("_llm_model", "")
            except (OSError, ValueError):
                pass
        if batch_results and progress:
            progress(f"Reusing {len(batch_results)} saved results in batch {batch}/{total}.", batch - 1, total)
        def save_batch() -> None:
            if not checkpoint:
                return
            checkpoint.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=checkpoint.parent, delete=False) as tmp:
                temporary = Path(tmp.name)
                json.dump(batch_results, tmp, ensure_ascii=False)
            try:
                temporary.replace(checkpoint)
            finally:
                temporary.unlink(missing_ok=True)

        # Retry only missing entries once. Save accepted entries before the retry.
        for attempt in range(2):
            missing = requested - batch_results.keys()
            if not missing:
                break
            if attempt and progress:
                progress(f"Retrying {len(missing)} missing post(s) in batch {batch}/{total}…", batch - 1, total)
            subset = [item for item in payload if item["id"] in missing]
            try:
                response = rotator.complete(json.dumps({"items": subset}, ensure_ascii=False))
            except Exception as error:
                raise CurationFailure(f"Batch {batch}/{total}: {safe_failure(error)}") from error
            for item in response["items"]:
                if not isinstance(item, dict):
                    continue
                response_id = item.get("id")
                if not isinstance(response_id, (str, int)) or isinstance(response_id, bool):
                    continue
                response_id = str(response_id)
                if response_id in missing and response_id not in batch_results:
                    interpretation = validate_interpretation(item)
                    interpretation["_llm_provider"] = response.get("_provider", "Unknown provider")
                    interpretation["_llm_model"] = response.get("_model", "")
                    batch_results[response_id] = interpretation
            save_batch()
        missing = requested - batch_results.keys()
        if missing:
            raise CurationFailure(f"Batch {batch}/{total}: model omitted {len(missing)} post(s) after a targeted retry. Completed entries were saved.")
        results.update(batch_results)
        if progress:
            sources = sorted({f"{item.get('_llm_provider', 'provider unknown')} ({item.get('_llm_model', 'model unknown')})"
                              for item in batch_results.values()})
            provider_note = " with " + ", ".join(sources) if sources else ""
            progress(f"Completed batch {batch} of {total}{provider_note}.", batch, total)
    return results


def validate_interpretation(item: dict[str, Any]) -> dict[str, Any]:
    category = clean_text(item.get("category"), 60) or "Uncategorized"
    colors = [clean_text(x, 40) for x in item.get("colors", []) if isinstance(x, str)] if isinstance(item.get("colors"), list) else []
    sizes = [clean_text(x, 30).upper() for x in item.get("sizes", []) if isinstance(x, str)] if isinstance(item.get("sizes"), list) else []
    evidence = [clean_text(x, 240) for x in item.get("evidence", []) if isinstance(x, str)] if isinstance(item.get("evidence"), list) else []
    confidence = item.get("confidence")
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
        confidence = 0.0
    return {
        "is_product": item.get("is_product") is True,
        "group_key": safe_slug(clean_text(item.get("group_key"), 100)),
        "name": clean_text(item.get("name"), 120),
        "category": category,
        "description": clean_text(item.get("description"), 1_500),
        "colors": list(dict.fromkeys(colors)),
        "sizes": list(dict.fromkeys(s for s in sizes if s in SIZE_ORDER)),
        "confidence": min(1.0, max(0.0, float(confidence))),
        "evidence": evidence,
    }


def validate_evidence(item: dict[str, Any], caption: str) -> list[str]:
    normalized_caption = " ".join(caption.casefold().split())
    return [
        quote for quote in item["evidence"]
        if " ".join(quote.casefold().split()) not in normalized_caption
    ]


def build_curation(records: list[dict[str, Any]], interpretations: dict[str, dict[str, Any]], brand: str) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for record in records:
        suggestion = interpretations[record["id"]]
        bad_evidence = validate_evidence(suggestion, record["caption"])
        is_product = suggestion["is_product"] and not bad_evidence
        price = record["price"]
        price_source = "caption" if price is not None else "default NPR 1,000"
        if is_product and price is None:
            price = DEFAULT_PRICE
        blockers: list[str] = []
        if not is_product:
            blockers.append("not_confirmed_as_product")
        if not record["images"]:
            blockers.append("no_local_product_image")
        if bad_evidence:
            blockers.append("model_evidence_not_found_in_caption")
        if is_product and not suggestion["name"]:
            blockers.append("missing_product_name")
        entries.append({
            "id": record["id"],
            "shortcode": record["shortcode"],
            "is_product": is_product,
            "group_key": suggestion["group_key"],
            "name": suggestion["name"],
            "category": suggestion["category"],
            "description": suggestion["description"],
            "colors": suggestion["colors"],
            "sizes": suggestion["sizes"],
            "confidence": suggestion["confidence"],
            "evidence": suggestion["evidence"],
            "evidence_errors": bad_evidence,
            "llm_provider": suggestion.get("_llm_provider", "Saved checkpoint (provider unknown)"),
            "llm_model": suggestion.get("_llm_model", ""),
            "price_npr": price,
            "price_source": price_source if is_product else None,
            "stock": DEFAULT_STOCK,
            "status": "draft",
            "review_status": "needs_owner_review",
            "blockers": blockers,
            "source_caption": record["caption"],
            "source_images": [str(path) for path in record["images"]],
        })
    return {"schemaVersion": 1, "brand": brand, "posts": entries}


def merge_branded_group_aliases(groups: dict[str, list[dict[str, Any]]], brand: str) -> None:
    brand_slug = safe_slug(brand, fallback="")
    if not brand_slug:
        return
    prefixes = [f"{brand_slug}-"]
    letters = brand_slug.split("-")
    if len(letters) > 1 and all(len(letter) == 1 for letter in letters):
        prefixes.append("".join(letters) + "-")

    for key in sorted(groups):
        for prefix in prefixes:
            base = key.removeprefix(prefix)
            if base == key or base not in groups:
                continue
            categories = {post["category"].casefold() for post in groups[key] + groups[base]}
            if len(categories) != 1:
                continue
            for post in groups.pop(key):
                post.setdefault("model_group_key", post["group_key"])
                post["group_key"] = base
                groups[base].append(post)
            break


def grouped_products(curation: dict[str, Any]) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in curation["posts"]:
        if item["is_product"] and not item["blockers"]:
            groups[str(item["id"])].append(item)
    products: list[dict[str, Any]] = []
    for key, posts in sorted(groups.items()):
        explicit_prices = {post["price_npr"] for post in posts if post["price_source"] == "caption"}
        if len(explicit_prices) > 1:
            for post in posts:
                post["blockers"].append("conflicting_explicit_prices_in_product_group")
            continue
        price = next(iter(explicit_prices), DEFAULT_PRICE)
        colors: dict[str, str] = {}
        for post in posts:
            for color in post["colors"]:
                colors.setdefault(color.casefold(), color)
        sizes = list(dict.fromkeys(size for post in posts for size in post["sizes"]))
        images = list(dict.fromkeys(path for post in posts for path in post["source_images"]))
        descriptions = list(dict.fromkeys(post["description"] for post in posts if post["description"]))
        products.append({
            "group_key": key,
            "name": posts[0]["name"],
            "category": posts[0]["category"],
            "description": "\n".join(descriptions) or f"Product details based on the original {curation['brand']} Instagram posts.",
            "colors": list(colors.values()),
            "sizes": sizes,
            "price_npr": price,
            "price_source": "caption" if explicit_prices else "default NPR 1,000",
            "stock": DEFAULT_STOCK,
            "status": "draft",
            "posts": posts,
            "images": images,
        })
    return products


def markdown_for(product: dict[str, Any], sku: str, brand_slug: str) -> str:
    colors = product["colors"] or [""]
    sizes = product["sizes"] or [""]
    headings = (["Colour"] if product["colors"] else []) + (["Size"] if product["sizes"] else []) + ["Stock", "SKU"]
    rows = [f"| {' | '.join(headings)} |", f"| {' | '.join('---' for _ in headings)} |"]
    for index, (color, size) in enumerate(((c, s) for c in colors for s in sizes), start=1):
        cells = ([color] if product["colors"] else []) + ([size] if product["sizes"] else []) + [str(DEFAULT_STOCK), f"{sku}-V{index:02d}"]
        rows.append(f"| {' | '.join(cells)} |")
    description = product["description"].replace("|", "\\|")
    price_note = "\n\nPrice note: NPR 1,000 is the configured default; confirm the final price before publishing." if product["price_source"] != "caption" else ""
    return "\n".join([
        "# Name", product["name"],
        "", "## Price", str(product["price_npr"]),
        "", "## Description", description + price_note,
        "", "## Tags", f"instagram, {brand_slug}, review-before-publish",
        "", "## Sku", sku,
        "", "## Status", "Draft",
        "", "## Variants", *rows, "",
    ])


def write_zip(products: list[dict[str, Any]], output: Path, brand_slug: str) -> int:
    output.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    total_bytes = 0
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for product in products:
            folder = f"{safe_slug(product['category'])}/{safe_slug(product['name'])}-{product['group_key']}"
            sku = product.get("sku") or brand_slug[:8].upper() + "-IG-" + safe_slug(product["group_key"]).upper()[:24]
            details = markdown_for(product, sku, brand_slug).encode("utf-8")
            archive.writestr(f"{folder}/details.md", details)
            count += 1
            total_bytes += len(details)
            for index, path_text in enumerate(product["images"]):
                path = Path(path_text)
                data = path.read_bytes()
                ext = image_extension(data)
                if ext is None or len(data) > MAX_IMAGE_BYTES:
                    continue
                role = "primary" if index == 0 else f"gallery{index}"
                archive.writestr(f"{folder}/{role}.{ext}", data)
                count += 1
                total_bytes += len(data)
            if count > MAX_FILES or total_bytes > 2 * 1024 * 1024 * 1024:
                raise ValueError("Generated ZIP exceeds catalogue importer entry or expanded-size limits")
    if output.stat().st_size > MAX_ZIP_BYTES:
        output.unlink(missing_ok=True)
        raise ValueError("Generated ZIP exceeds the catalogue importer 500 MB limit")
    return count


def find_profile(source: Path, requested: str | None) -> tuple[Path, dict[str, Any]]:
    if requested:
        path = Path(requested).expanduser()
        if not path.is_absolute():
            path = source / path
        candidates = [path]
    else:
        candidates = []
        for path in sorted(source.glob("*.json")):
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(value, dict) and isinstance(value.get("profile"), dict) and isinstance(value.get("posts"), list):
                candidates.append(path)
    valid: list[tuple[Path, dict[str, Any]]] = []
    for path in candidates:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"Cannot read profile JSON {path.name}: {error}") from error
        if isinstance(value, dict) and isinstance(value.get("profile"), dict) and isinstance(value.get("posts"), list):
            valid.append((path, value))
    if not valid:
        raise ValueError("No Instagram profile manifest with profile metadata and a posts array found. Use --profile to select a JSON manifest.")
    if len(valid) > 1:
        names = ", ".join(path.name for path, _ in valid)
        raise ValueError(f"Found multiple profile manifests ({names}); select one with --profile.")
    return valid[0]


def profile_brand(data: dict[str, Any], path: Path) -> str:
    profile = data.get("profile")
    if isinstance(profile, dict):
        for key in ("full_name", "name", "username"):
            value = clean_text(profile.get(key), 100)
            if value:
                return value
    return path.stem.removesuffix("_profile").replace("_", " ").replace("-", " ").title()


@dataclass(frozen=True)
class CatalogueExport:
    report: Path
    output: Path | None
    products: int = 0
    files: int = 0
    default_prices: int = 0


def load_curation_env() -> None:
    load_dotenv(SCRIPT_DIR / "instagram-import.env")
    load_dotenv(WORKSPACE / ".env")


def curate_export(
    source: Path,
    profile_path: Path,
    data: dict[str, Any],
    *,
    chunk_size: int,
    delay: float,
    retries: int,
    output: Path | None = None,
    report: Path | None = None,
    progress: Progress | None = None,
    preview_only: bool = False,
) -> CatalogueExport:
    if chunk_size < 1 or not isfinite(delay) or delay < 0 or retries < 0:
        raise ValueError("Chunk size must be positive; delay and retries must be finite and non-negative.")
    models = [x.strip() for x in os.getenv("LLM_MODELS", "").split(",") if x.strip()]
    if not models:
        raise ValueError("Set LLM_MODELS in scripts/instagram-import.env.")
    base_url = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    api_key = os.getenv("LLM_API_KEY", "")
    if "groq.com" in base_url and not api_key:
        raise ValueError("Set LLM_API_KEY in scripts/instagram-import.env for Groq.")
    fallback_name = os.getenv("LLM_FALLBACK_PROVIDER", "").strip().lower()
    fallback_provider: StructuredFallback | None = None
    fallback_models: list[str] = []
    if fallback_name:
        if fallback_name != "gemini":
            raise ValueError("LLM_FALLBACK_PROVIDER must be gemini or empty.")
        fallback_api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not fallback_api_key:
            raise ValueError("Set GEMINI_API_KEY in scripts/instagram-import.env to enable the Gemini fallback.")
        fallback_models = [model.strip() for model in os.getenv("LLM_FALLBACK_MODELS", "gemini-2.5-flash").split(",") if model.strip()]
        if not fallback_models:
            raise ValueError("Set at least one model in LLM_FALLBACK_MODELS.")
        fallback_provider = GeminiStructuredFallback(
            fallback_api_key,
            os.getenv("GEMINI_API_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"),
        )

    brand = profile_brand(data, profile_path)
    brand_slug = safe_slug(brand)
    records = [post_record(post, index, source) for index, post in enumerate(data["posts"])]
    rotator = ModelRotator(
        models, base_url, api_key, delay, retries, progress,
        fallback_provider=fallback_provider, fallback_models=fallback_models, run_id=source.name,
    )
    interpretations = interpret_batches(records, rotator, chunk_size, progress, checkpoint_dir=source / ".curation-checkpoints")
    if progress:
        progress("Preparing the catalogue files…", None, None)
    rotator.print_rate_limit_summary()
    curation = build_curation(records, interpretations, brand)
    products = grouped_products(curation)
    report = report or source / f"{brand_slug}-curation.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(curation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ready = [product for product in products if product["images"]]
    if not ready:
        return CatalogueExport(report, None)

    if preview_only:
        for product in ready:
            product["sku"] = brand_slug[:8].upper() + "-IG-" + safe_slug(product["group_key"]).upper()[:24]
        revisions = source / "revisions"
        archives = sorted(revisions.iterdir(), key=lambda path: path.stat().st_mtime, reverse=True) if revisions.exists() else []
        prior = next((path / "catalogue-draft.json" for path in archives if (path / "catalogue-draft.json").exists()), None)
        if prior:
            previous = json.loads(prior.read_text())["products"]
            def identity(product):
                return (product["group_key"], tuple(sorted(str(post.get("pk", post.get("id", ""))) for post in product["posts"])))
            for product in ready:
                matches = [old for old in previous if identity(old) == identity(product)]
                if len(matches) == 1 and all(identity(product)[1]):
                    product["sku"] = matches[0].get("sku", product["sku"])
        draft = source / "catalogue-draft.json"
        if not draft.exists():
            draft.write_text(json.dumps({"brand_slug": brand_slug, "products": ready}, indent=2))
        return CatalogueExport(report, None, len(ready))
    output = output or source / f"{brand_slug}-import-ready.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, suffix=".zip.tmp", delete=False) as temporary:
        staging_path = Path(temporary.name)
    try:
        count = write_zip(ready, staging_path, brand_slug)
        staging_path.replace(output)
    finally:
        staging_path.unlink(missing_ok=True)
    defaults = sum(product["price_source"] != "caption" for product in ready)
    return CatalogueExport(report, output, len(ready), count, defaults)


def main() -> int:
    load_curation_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(os.getenv("IMPORT_SOURCE", str(DEFAULT_SOURCE))))
    parser.add_argument("--profile", type=str, default=os.getenv("IMPORT_PROFILE_FILE"), help="profile manifest; auto-detected when exactly one is present")
    parser.add_argument("--output", type=Path, help="ZIP path (default: <source>/<profile>-import-ready.zip)")
    parser.add_argument("--report", type=Path, help="curation JSON path (default: <source>/<profile>-curation.json)")
    parser.add_argument("--chunk-size", type=int, default=int(os.getenv("LLM_CHUNK_SIZE", "5")))
    parser.add_argument("--delay", type=float, default=float(os.getenv("LLM_DELAY_SECONDS", "2")))
    parser.add_argument("--retries", type=int, default=int(os.getenv("LLM_MAX_RETRIES", "3")))
    parser.add_argument("--dry-run", action="store_true", help="inspect files and price evidence; make no model calls or ZIP")
    args = parser.parse_args()
    source = args.source.expanduser().resolve()
    if args.chunk_size < 1 or args.delay < 0 or args.retries < 0:
        parser.error("chunk size must be positive; delay and retries cannot be negative")
    try:
        profile_path, data = find_profile(source, args.profile)
        if args.dry_run:
            brand = profile_brand(data, profile_path)
            records = [post_record(post, index, source) for index, post in enumerate(data["posts"])]
            product_hints = sum(deterministic_interpretation(record)["is_product"] for record in records)
            priced = sum(record["price"] is not None for record in records)
            with_images = sum(bool(record["images"]) for record in records)
            print(f"Profile: {brand} ({profile_path.name}). Posts: {len(records)}; product-like caption hints: {product_hints}; explicit prices: {priced}; posts with local images: {with_images}.")
            print("Dry run: no LLM calls and no import ZIP created.")
            return 0

        export = curate_export(
            source, profile_path, data,
            chunk_size=args.chunk_size, delay=args.delay, retries=args.retries,
            output=args.output.expanduser().resolve() if args.output else None,
            report=args.report.expanduser().resolve() if args.report else None,
        )
        print(f"Saved curation report: {export.report}")
        if export.output is None:
            print("No confirmed product groups with usable local photos; no ZIP was created.")
            return 0
        print(f"Created {export.output} with {export.products} draft products and {export.files} catalogue files.")
        print(f"Products using the explicit NPR {DEFAULT_PRICE} default: {export.default_prices}. Stock is 0 pending owner entry.")
        return 0
    except (OSError, ValueError, json.JSONDecodeError, zipfile.BadZipFile, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
