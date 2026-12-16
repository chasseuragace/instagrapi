# Possible scraper enhancements

The scraper turns a local Instagram download into a draft catalogue ZIP for
Admin. Today, **Generate ZIP** runs model curation and packaging in one step,
and the JSON report explains what was included. These are proposals for future
work, in suggested order.

## 1. Review products before building the ZIP

Split the screen into **Curate posts**, **Review drafts**, and **Build ZIP**.
Show each proposed product beside its source captions and photos. Let the user
include or exclude posts, merge or split groups, choose the cover photo, and
correct names, categories, prices, colours, and sizes. Mark missing photos,
conflicting prices, and the NPR 1,000 default clearly. Show how many posts were
fetched, how many products are ready, and how many need review.

Save model suggestions and user edits separately in the job folder. Build the
ZIP from the reviewed data using the existing Python writer, so changing a
colour or rebuilding the same archive needs no new model call. Start here
because the SHEY run exposed a duplicate across model batches and missing
colour data. A review screen makes both issues visible before import.

## 2. Resume a download or curation job

Add a local list of past jobs so the user can reopen a completed export after
restarting the UI. Save each accepted model batch as it finishes. On retry,
reuse batches with the same input, prompt version, and model settings, and
resume at the first unfinished batch. Let the user explicitly request fresh
suggestions. Keep the last good ZIP available while a replacement is being built.

This matters most for longer exports, where repeating completed work adds
provider calls and a retry can produce different suggestions.

### Save the input and result of each model call

Keep one local record per attempt inside the job folder. Save the exact
redacted captions, reference IDs, media counts, category choices, product
candidates, and instructions that went into the call. Store the model,
settings, prompt and schema versions, the returned suggestions, and any
validation errors. Keep the mapping to the original post IDs locally. The
record excludes API keys, session credentials, and media files. Save it
before marking a batch complete so a reopened job can explain what happened.

### Retry once for a specific validation error

- If a response is missing posts or returns an invalid field or quote, keep
  the entries that passed validation. Retry the affected entries once within
  the run's retry budget, using the same redacted source captions and the
  specific validation error. Validate the new response before using it.
- If the product identity, category, or variant remains uncertain, flag it for
  review. A manual correction updates the reviewed draft and needs no model
  call. Provider outages and rate limits use the existing retry handling.
- Consider an optional **Re-evaluate selected posts** action later. It can
  send the selected redacted captions, the prior suggestion, current options,
  and a short instruction from the reviewer. Show the response as a proposed
  change for approval. Build the ZIP from the approved revision.

## 3. Improve evidence and grouping across batches

Try a first pass with a larger model on roughly 20 relevant captions, sized to
the input token budget. Ask it for a starter category list and candidate
product groups. Later batches receive those categories and a short list of
likely product matches with stable IDs. They can select an existing option or
propose a new one for review. Compare the results against the current workflow
before using this first pass by default.

When reconciling groups, apply exact matches and known brand aliases first. Show potential
duplicates with the names, colours, and source quotes side by side. Require an
explicit choice when the available evidence supports more than one grouping.
Record the model used for each batch and which quotes support each proposed
colour or size. Use short, batch-local reference IDs for model requests and
map them back to Instagram post IDs inside Python.

For an already identified product, consider captions on posts without photos
as supporting evidence. Add their details only after a group match is
confirmed. The product still needs a usable image from another post. This
would recover data such as a colour list that appears only in a video caption.

## 4. Let staff choose what to export

Once the review screen exists, allow users to select the ready products they
want in the ZIP. Keep this separate from the recent post count, which controls
how much Instagram content is inspected. Support colour-specific photos where
the user can confidently match them. For video-only products, a later option
could make stills locally and let the user choose a cover frame.

## 5. Select Instagram posts by date and count

Show Instagram's profile post count after profile lookup. When a user chooses
a date range, list post metadata page by page for that selection, then
download the chosen media. With a count and dates together, take the latest
matching posts up to the requested count. With dates only, show the fetch
limit alongside the results. Count video posts for the selection and show
video items inside carousels separately when their metadata is available.

A separate [pre-download post and media review draft](pre-download-media-review.md)
covers thumbnails, manual video frame capture, and approving media before export.

## How to check the first release

- Replay a controlled fixture based on the SHEY case. Two drafts should remain
  after grouping, and the Stormlite draft should have six unique colours and
  25 photos. Use synthetic captions and images in version control.
- Change an approved draft in the review screen, rebuild it without a provider
  call, and verify the ZIP in Admin.
- Simulate a model error halfway through curation, restart the UI, and verify
  that completed batches and user edits remain available.
- Return a malformed result for one post and verify that only that post is
  retried with the recorded caption. Keep it in review if the second result
  still fails validation.
- Compare the larger first pass with the current batching on small and varied
  catalogues. Measure missed duplicates, incorrect merges, category consistency,
  and model calls or tokens per run.

The scraper stays a local preparation tool. Admin remains responsible for
accepting the archive and publishing the products.
