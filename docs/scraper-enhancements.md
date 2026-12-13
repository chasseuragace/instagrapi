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

## 3. Improve evidence and grouping across batches

Keep exact group matches and brand aliases as the first pass. Show potential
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

## How to check the first release

- Replay a controlled fixture based on the SHEY case. Two drafts should remain
  after grouping, and the Stormlite draft should have six unique colours and
  25 photos. Use synthetic captions and images in version control.
- Change an approved draft in the review screen, rebuild it without a provider
  call, and verify the ZIP in Admin.
- Simulate a model error halfway through curation, restart the UI, and verify
  that completed batches and user edits remain available.

The scraper stays a local preparation tool. Admin remains responsible for
accepting the archive and publishing the products.
