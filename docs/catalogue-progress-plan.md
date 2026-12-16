# Catalogue curation progress

## Problem

A batch label currently covers the entire provider call and its retries.
A user cannot distinguish inference, a timeout, retrying, or a quota wait.
Completed batch checkpoints exist, but the UI does not explain their value.

## User experience

Show a progress panel in the Catalogue section while preparation runs.
Keep the existing job status accessible after reopening or refreshing.

Display the current batch and total, number of saved batches, active model,
operation, attempt number and limit, and elapsed request time. For example:

- Batch 5 of 6 · 4 batches saved
- Waiting for Groq response · model name · attempt 1 of 4
- Request elapsed 42 s · request timeout 180 s

On timeout, explain that the request timed out and show the next attempt and
model. On HTTP 429 or a quota wait, show the reason, retry time and a countdown
when the provider supplies a delay. Distinguish daily quota exhaustion from
temporary rate limits when the response provides enough information.

Show targeted retries for omitted or invalid post results with the affected
post count. Indicate cache reuse explicitly. When curation completes, show
grouping and validation, saving the catalogue preview, and ready for review.
ZIP packaging has its own progress state after the reviewer requests it.

On failure, keep a persistent summary with the stage, sanitized cause,
completed saved work, and a Retry preparation action. State that matching
completed batches will be reused. Keep the last good preview available.

Use an activity indicator during an unresolved request. The progress bar
represents completed batches. Elapsed time derives from a server timestamp.
Avoid estimated completion percentages within an individual model request.

## Implementation

Extend structured progress events shared by the converter and local UI.
Preserve existing CLI progress callbacks while adding optional operation
details. Record provider, model, batch, saved count, attempt, maximum attempts,
request start, timeout, retry time, and a sanitized reason in the job snapshot.

Emit events before every provider call, after successful parsing, on each
exception, before waits, on cache reuse, and after checkpoint writes.
Publish targeted retries through the same mechanism. Keep API keys, source
captions, and raw provider bodies out of browser status and routine logs.

SSE sends the latest snapshot on reconnect. The browser updates elapsed time
and countdowns locally from timestamps and stops timers on terminal states.
A failed SSE connection should explain reconnection separately from provider
work. Mirror meaningful transitions in server logs with job and batch IDs.

Add Retry preparation using the existing checkpoint matching. Persist terminal
failure details so restarting the tool can explain the last outcome.
An interrupted process becomes an interrupted state on restore and can resume.

## Verification

Use controlled provider responses to cover a slow response, timeout then
success, HTTP 429 with Retry-After, exhausted retries, omitted posts, checkpoint
reuse, SSE reconnect, browser refresh, and process restart. Verify status
transitions and saved counts match the actual calls and checkpoint writes.
Run one live preparation to verify the UI reports the configured provider
and model. Confirm the resulting preview and ZIP remain usable.
