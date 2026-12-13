# Local Instagram catalogue tool

Build a local browser UI in `insta_scrape` for the existing Instagram to catalogue ZIP workflow. Admin continues to validate and import the ZIP. The UI runs on the Mac that owns the session and output files.

## User flow

1. **Collect profile.** Paste an Instagram profile URL and show the returned handle, name, profile photo, bio, and post count. Accept only a supported Instagram profile URL, extract its handle, and resolve the profile via the existing `instagrapi` client and saved local session. Use the returned profile ID for subsequent work. This step fetches profile metadata and its photo.
2. **Fetch posts.** Choose a positive, bounded number of recent posts and whether to fetch videos. Default videos to off. The count applies to posts inspected, including skipped videos. Always collect captions and available photos. Honor the toggle for standalone videos and video items inside carousels. Use the existing export manifest shape and isolated directories under `downloads/`. Show actual counts after Instagram lists the posts, and an indeterminate status during the listing call.
3. **Generate ZIP.** Run the existing catalogue converter against that job’s manifest using the configured model endpoint. Show batch progress and any provider wait that delays the job. Keep the existing pricing, draft, stock, and ZIP format rules. The curation report remains available when no products qualify. Video files stay with the export and the catalogue needs a usable still image for each product.
4. **Show in Finder.** Display the generated ZIP path and let the user click it or a clearly labeled action to select the file in Finder. Resolve the file from the completed job on the server and pass the verified path to macOS's Finder selection API. Surface a missing file or operating system error in the UI.

## Implementation

- Serve one screen from FastAPI using Jinja, local CSS, and a small JavaScript file. The browser uses HTTP requests to start work and `EventSource` to receive server-sent events. Serve everything from the same loopback address.
- Separate profile lookup, post export, and catalogue generation into callable functions shared by the UI and CLI. Keep both existing command paths, arguments, default behavior, and manifest compatibility. The downloader CLI continues to fetch videos by default. Use structured progress callbacks so the UI can report work without parsing console text.
- Store workflow state in the local process. Run blocking Instagram and model calls in a background worker with one active operation at a time. Validate state transitions on the server, publish progress and terminal errors over SSE, and send the latest snapshot when a tab reconnects. Keep downloads available when ZIP generation fails so the user can retry that stage. Publish a ZIP only after it has been written successfully.
- Reuse the configured `.env` files and saved Instagram session on the server. When Instagram rejects an expired session or the session file is missing, show two terminal commands to refresh it. Both run the existing login helper and prompt privately for credentials, with `--two-factor` added for two-factor accounts. Validate loopback host and same-origin mutations. Expose only job-owned artifacts and generated profile images through tightly scoped routes. Keep session details, credentials, and raw provider errors out of browser responses. Avoid passing untrusted strings to a shell. Keep generated files, credentials, and local diagnostics out of Git.
- Update quota handling so an expired reset allows a model to be considered again. Preserve model rotation and honor provider retry delays. Report waits as status with a duration rather than estimating a percentage.
- Add `./run_scraper_ui.sh` to check the optional UI dependencies and local model configuration before serving the API and frontend together. Document how to install the dependencies and configure the model endpoint without exposing the key. Keep UI files and dependencies separate from the upstream Python library.

## Acceptance checks

- Run both existing CLI entry points, including a downloader call and a converter dry run on an export. Confirm existing flags and manifest behavior.
- Cover profile URL validation, the video toggle for a mixed carousel, reconnecting to the current job, retrying ZIP generation without downloading again, and reopening after a missing output file. Use controlled inputs for cases that live accounts may not reproduce.
- Walk the browser through profile collection, post fetch, SSE progress, live ZIP generation using the configured provider, and **Show in Finder**. Verify the generated archive and confirm Finder selects that exact file. The local Stryde profile and existing credentials can be used for this check if available.
- If Instagram or the model endpoint refuses a live step, record the exact stage and sanitized outcome. Exercise that stage with a controlled fixture separately and identify which results came from the fixture.
