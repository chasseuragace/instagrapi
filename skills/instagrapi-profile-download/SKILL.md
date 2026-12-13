---
name: instagrapi-profile-download
description: Download an authorized Instagram profile's details, profile picture, recent post captions, photos, carousels, and videos with this repository's instagrapi setup.
---

# Instagram profile and post download

Use this skill when the user asks to retrieve profile data and recent feed media using the `instagrapi` checkout in this repository. Handle only the account and post count the user specified. Do not view stories unless requested. Do not follow, like, comment, message, or upload.

## Workflow

1. Check that this repository and `examples/download_profile.py` are present. Use the repository's `.venv` if available; the current instagrapi release requires Python 3.11 or newer.
2. Authentication requires a local instagrapi settings file. If none exists, have the user authenticate locally with `examples/diagnose_login.py`; prompt for a current two factor code using `--two-factor` when required. Never ask for or echo passwords, 2FA codes, session IDs, cookies, or settings-file contents in chat or tool output.
3. Treat the settings file as a bearer credential. Do not commit, copy, print, or include it in deliverables. Prefer the ignored project-root `ig_settings.json`; check that it is ignored before using it.
4. Run the downloader for the requested username and amount, for example:

   ```bash
   .venv/bin/python examples/download_profile.py USERNAME --session-file ig_settings.json --amount 10 --folder downloads
   ```

   This saves profile fields (including bio and counts), the profile picture, captions, and photo/video/carousel media. It writes a JSON manifest in the downloads folder.
5. Verify the manifest contains the requested profile fields and number of posts. Check that every listed media file exists and has a nonzero size; report media-type totals and whether videos downloaded. If a request fails with authorization, challenge, or rate-limit errors, stop and report the observed failure. Ask for a valid local session or user action as needed; do not retry repeatedly or try to evade Instagram restrictions.
6. Report the output paths and counts. Link the manifest and useful media files. Keep any personal contact details found in a bio or caption out of the chat summary unless the user explicitly asks to see them.

## Scope and limits

- Download only content the user is authorized to access. A public account may still require an authenticated session because Instagram's anonymous endpoints can return 401.
- The library can download feed photos, carousel items, and videos. This workflow does not fetch stories.
- Do not expose account session files or diagnostic data. A sanitized login diagnostic may be inspected for outcome and error category only; never dump its full contents when it may contain user information.
