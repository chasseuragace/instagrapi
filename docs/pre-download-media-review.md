# Pre-download post and media review

Draft for discussion.

## Feasibility

The spike used macOS AVFoundation to open Reel `C5s-j99t8Pg` from
`secretdoor.clo`, seek to 20.64 s and 61.92 s, and save two distinct
720 × 1280 JPEGs. No video file was saved. The converter accepted both
stills through its existing image reader. The caption produced no product
hint in the dry run. Model curation, ZIP creation, interactive browser
playback, and network bytes transferred were outside that check.

## Proposed workflow

1. **Preview posts.** After collecting a profile, list a bounded set of recent
   posts. Show a thumbnail, caption, date, and media type. For carousels, show
   the individual items. Load small previews as needed. Let the reviewer
   exclude entire posts, such as festival greetings, or individual carousel
   items. Start with the existing count control and add date filters after
   the review flow works.
2. **Curate media.** Open one video at a time. Play, pause, scrub, and use
   **Add frame** to capture the displayed frame. Show a strip of saved stills
   with timestamps and let the reviewer remove or reorder them. Photos are
   selected by default. Video frames require an explicit selection.
3. **Review the selection.** Show included posts, selected photos and stills,
   and posts without usable media. Let the reviewer keep a post's caption as
   evidence when useful. A standalone product still needs a usable image.
4. **Download selected photos.** Save the approved full resolution photos and
   reuse the stills already captured during review. Write the existing export
   manifest, then offer the existing catalogue action. Excluded posts stay
   out of the manifest. The proposed draft product review remains a separate
   step for grouping, prices, variants, and cover photos.

## Polish the existing scraper UI

Treat the scraper as a desktop catalogue workspace. Give the existing profile,
export, and ZIP screens the same visual structure as post review. Use consistent
typography, spacing, buttons, and status messages. Make the next action clear
at each stage.

- Make recent and resumable jobs easy to scan. Show the profile, last activity,
  current stage, and the action that resumes work.
- Give review a thumbnail grid with a larger detail pane for captions and video.
  Keep selection counts and the primary action visible while scrolling. On
  narrower screens, stack the detail view and keep the same controls accessible.
- Show progress beside the action that started it. Distinguish loading, empty
  results, provider waits, errors, and completed stages. Put retry actions next
  to failures and show which work is already saved.
- Give completed exports a clear summary with product count, review warnings,
  and direct actions for the ZIP and curation report. Make the workflow usable
  by keyboard with visible focus and accessible labels.

Start by polishing the current profile, resume, progress, and result screens.
Use those components as the foundation for the preview and frame tools. Review
both flows at desktop and narrower widths before calling the UI complete.

## Implementation order

- First prototype browser playback and seeking with the same Reel. Try
  capturing the displayed frame at the source dimensions. If browser access
  requires a local relay, resolve video URLs server side from job-owned post
  IDs, forward byte ranges, and keep the existing loopback origin checks.
  Never accept a caller-supplied upstream URL. Refresh expired media URLs by
  source ID and surface a retry action if playback or capture still fails.
- Keep AVFoundation as a candidate for server-side capture on macOS if browser
  capture is unreliable. Use it only after checking that its saved timestamp
  matches what the reviewer saw. Record the requested and actual timestamps
  where available. Video bytes can be buffered or transferred during playback
  and seeking. Keep only the accepted image files as export artifacts.
- Persist decisions by post ID and carousel item ID, with still order,
  timestamps, and image paths. Restore them when reopening a job and keep
  successful downloads if one item fails. Gate catalogue generation on the
  finalized export and preserve the existing saved-export flow.
- Add **Suggest frames** after manual capture works. Start with a few evenly
  spaced candidates on demand. Measure seek time and bytes before adding
  automatic sampling or blur and duplicate detection.

## First release checks

- Play a Reel in the UI, save two frames, reload, and verify both timestamps,
  images, and their order survive. Repeat on a mixed photo/video carousel.
- Exclude a festival post and a carousel item. Confirm neither appears in the
  finalized manifest or queues a full media fetch.
- Simulate expired media URLs and a failed photo download. Check that
  selections and completed files survive retries.
- Build a ZIP using a known qualifying product and verify both frame files
  are present and readable. Confirm no video file appears in the job folder.
  Record seek latency and bytes requested during the two captures.
