---
name: instagram-profile-to-catalogue-import
description: Convert any downloaded Instagram profile export into a draft product-import ZIP using batched, rate-limited LLM interpretation and deterministic validation.
---

# Instagram profile export to catalogue import

Use this after `instagrapi-profile-download` has saved a profile manifest and media. It works with any downloaded Instagram profile; the brand is inferred from the manifest and files are written under the selected source folder.

## Workflow

1. Read only the profile manifest and verify that the referenced post media exists. Do not inspect, print, or copy `ig_settings.json`, cookies, login diagnostics, passwords, or session material.
2. Check `scripts/instagram-import.env` for `LLM_BASE_URL`, `LLM_API_KEY`, and a comma-separated `LLM_MODELS` list. Never print the key. The script also accepts settings from the workspace `.env` or process environment. The script sends batches of captions and image-presence metadata; it does not upload image files or profile bios. The default batch size is five posts, calls wait two seconds, and model IDs rotate in order for every request, including retries.
3. Run `python3 scripts/prepare_instagram_profile_import.py --dry-run` first. This auto-detects the only manifest in `downloads/` (or pass `--profile filename.json` when there is more than one), and checks post/media counts and deterministic price evidence without making LLM calls.
4. Run `python3 scripts/prepare_instagram_profile_import.py` to curate and create outputs. The LLM suggests product classification, grouping, category, name, description, and explicit colors/sizes. Code checks local image paths and formats, extracts only prices written in captions, applies the configured NPR 1,000 fallback to identified products without a caption price, and creates the ZIP. The LLM is never asked for a price. Output filenames are based on the profile name.
5. Review the generated `<profile>-curation.json` beside the source export. Check product grouping, generated copy, variants, and `price_source`. Products using the NPR 1,000 default are labeled in their import description. All generated products are Draft with stock 0 so the owner can review price and stock before publishing.
6. Validate the generated ZIP in the storefront Admin Import page before importing it. Report any products blocked due to missing images or conflicting explicit prices; do not silently remove those conditions from the curation report.

## Configuration

Copy `scripts/instagram-import.env.example` to `scripts/instagram-import.env` and set the provider key and model names. This local file is ignored by Git. The example rotates through `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`, and `openai/gpt-oss-120b`; change this comma-separated list to any models enabled for the account. The implementation uses the OpenAI-compatible `/chat/completions` protocol, which supports hosted providers and local model servers. Set `LLM_CHUNK_SIZE`, `LLM_DELAY_SECONDS`, and `LLM_MAX_RETRIES` to fit the provider and device. Do not put secrets in the profile JSON, ZIP, generated report, or chat output.

## Important behavior

- LLM interpretation is one request per chunk, not one request per product. Models rotate in order. When the provider returns rate-limit headers, the importer tracks per-model remaining requests and tokens, skips a model that has exhausted its daily request allowance, waits for the earliest token/retry reset when every available model is temporarily throttled, and prints the latest limits plus response token usage. It also respects `Retry-After`; providers without these headers continue using the configured delay and normal retry behavior.
- Product data remains reviewable: source post ID, caption, image paths, model evidence, and price provenance are recorded in the JSON report.
- A missing price uses the owner's explicitly selected NPR 1,000 default. It is not represented as a caption-sourced price, and the generated product remains Draft.
- Videos are not included as product photos; only validated local JPEG, PNG, or WEBP files enter the ZIP.
- The ZIP follows the importer layout: `<category>/<product-folder>/details.md` and `primary`/`galleryN` image files. The existing Kafal export script remains separate and unchanged.
