# Instagram scraper in the store-ecommerce workflow

The Instagram scraper is the catalogue preparation stage in the combined
store-ecommerce workspace. It is a separate repository and is not part of the
running storefront or its deployment.

## How the three repositories fit together

1. **Instagram scraper (`insta_scrape`)** downloads a selected profile's post
   captions and media into a local `downloads/` folder, then prepares the
   selected posts as a draft catalogue ZIP.
2. **Admin and API (`admin`)** is the system of record. Staff upload the ZIP in
   the Admin import flow; the API validates it and writes approved catalogue
   data to the store database.
3. **Storefront (`storefront`)** reads published products and store settings
   through the Admin/API and presents them to shoppers.

```text
Instagram → local profile export → draft catalogue ZIP → Admin import/API/database → Storefront
```

The scraper never writes to the store database. Its ZIP is an input for the
Admin import feature; the Admin/API remains responsible for validation,
categories, product records, inventory, and publication.

## Local workflow

Run commands from this repository, which lives beside `admin/` and
`storefront/` in the `store-ecommerce/` workspace.

### Use the local browser app

Set up the Python environment and install the app dependencies once. If the
repository was moved, rerun the install to update the editable checkout path.

```sh
uv venv --python 3.11 .venv   # only if .venv does not already exist
uv pip install --python .venv/bin/python -e . -r local_catalogue_ui/requirements.txt
./run_scraper_ui.sh
```

Open [the local app](http://127.0.0.1:8765/) in a browser on the Mac running the
launcher. Set `SCRAPER_UI_PORT` before launching if that port is in use. The
launcher checks the Python dependencies and model configuration. The model key
and names come from the ignored `scripts/instagram-import.env` or process
environment. Instagram uses the saved `ig_settings.json` in this repository,
or the local path passed in `IG_SESSION_FILE`.

Paste an Instagram profile URL and use **Collect profile**, **Fetch posts**,
then **Generate ZIP**. The browser shows progress and keeps the current job when
you refresh the tab. Use **Show in Finder** to select the ZIP. Job state is kept
while the launcher is running. The exports stay under `downloads/ui/` after
you quit the app. If the saved Instagram session needs refreshing, the app shows
terminal commands for username and password, with a separate command for a
two-factor sign-in. See [the implementation plan](local-scraper-ui-plan.md) for
server boundaries and acceptance checks, and [possible enhancements](scraper-enhancements.md)
for the next improvements to consider.

To run the local UI regression tests with controlled Instagram and model responses:

```sh
uv pip install --python .venv/bin/python -e . -r local_catalogue_ui/requirements-test.txt
.venv/bin/python -m unittest local_catalogue_ui.tests
```

### Use the existing command-line scripts

1. Use the local `instagrapi` setup and an authorized Instagram session to
   download the chosen profile's posts and media. The downloader writes a JSON
   manifest and media files under `downloads/`.
2. Run `python3 scripts/prepare_instagram_profile_import.py --dry-run` to
   confirm the manifest and local media were found.
3. Configure the local, Git-ignored `scripts/instagram-import.env`, then run
   `python3 scripts/prepare_instagram_profile_import.py`. This produces a
   profile-named curation report and import ZIP under `downloads/`.
4. Review the report and draft ZIP, then upload the ZIP through the Admin
   catalogue import screen. Confirm product grouping, descriptions, prices,
   variants, images, and stock before publishing products.

## What runs locally and what leaves the device

- The profile downloader uses the `instagrapi` library to make requests to
  Instagram and its media hosts. It does not use a browser automation service
  or a hosted scraping platform. Downloaded media and the profile manifest are
  saved locally.
- During ZIP AI curation, the script sends batched post captions, post IDs, and
  image-count/presence metadata to Groq by default. When Groq retries are
  exhausted or its quota is unavailable, the configured Gemini fallback can
  receive the same request. This path does not upload photos or the profile bio.
  Email addresses and phone-number patterns are redacted before sending, but
  caption text should still be treated as data shared with those providers.
- The separate Review posts caption-assistance feature sends the selected image
  files and caption text to its configured caption provider, Gemini by default.
  Keep provider keys in the ignored local environment file.

## Curation provider fallback

Groq remains the primary provider for ZIP curation. Set
`LLM_FALLBACK_PROVIDER=gemini` and list one or more Gemini model IDs in
`LLM_FALLBACK_MODELS` to enable fallback. The fallback uses the same
`GEMINI_API_KEY` and `GEMINI_API_BASE_URL` settings as Review posts caption
assistance. It runs after Groq retries fail or Groq quota selection cannot
continue. The UI reports the switch, and each accepted interpretation records
its provider and model in the saved checkpoint and curation report. Previously
completed checkpoint entries remain reusable when fallback is enabled.
- The curation report, generated ZIP, Instagram session settings, and provider
  key are local files. Do not commit profile downloads, generated exports,
  session files, API keys, or other private account data.
- The scraper writes request/response diagnostics and runtime errors to
  `downloads/ui/scraper-run.log`. It overwrites this file when the UI starts.
  Text prompts and provider responses are logged; image bytes are represented
  by their byte count and SHA-256 digest. API keys and authorization headers
  are omitted. The downloads directory is Git-ignored.

## Catalogue preparation behavior

- The model proposes product classification, grouping, category, name,
  description, and evidence-supported colors and sizes. Deterministic code
  validates local image files, extracts prices explicitly present in captions,
  creates importer-compatible folders, and builds the ZIP.
- The model is not asked to invent prices. If a post is identified as a
  product and has no caption price, the configured workflow uses NPR 1,000 and
  labels it for owner review.
- Exported products are Draft with stock 0. The ZIP is a starting point for
  review and must pass the Admin import validation before use in the store.
- The post count controls how many recent posts the scraper examines. The ZIP
  contains one draft per qualifying product group, so several posts about one
  item can produce one draft. The curation report shows which posts were
  excluded and why. There is no exact product count setting.
- Model calls are batched, rate limited, and rotated across the configured
  models. When returned by the provider, rate-limit headers guide model
  selection and reset waits.

## Repository boundaries

- This repository holds the upstream `instagrapi` library checkout and the
  local downloader/import-preparation scripts and skills.
- Admin/API owns store data and import acceptance.
- Storefront owns shopper-facing presentation and consumes the API.
- Releasing the store does not deploy or run this scraper. Its output only
  enters the store when an administrator imports the reviewed ZIP.
