# Local image caption assistance

## Feasibility and prerequisite

LM Studio answered GET /v1/models at http://127.0.0.1:1234 and listed
google/gemma-3-1b. Gemma 3 1B accepts text input. Image assistance requires
a vision model, such as a compatible Gemma 3 4B installation with vision support.
Verify the loaded runtime accepts image input before enabling generation.

References

- https://huggingface.co/blog/gemma3
- https://ai.google.dev/gemma/docs/core
- https://lmstudio.ai/docs/developer/openai-compat

## Review interaction

Show local caption service status and a Refresh status action in review.
List available models and allow selecting a supported vision model. Distinguish
service unavailable, no models, image support unavailable, checking, and ready.
Keep Generate caption disabled until the service and model are ready.
Check on opening review, manual refresh, and again when generation starts.

Each image post offers Generate caption. Let the user choose up to two photos,
bounded by the model's verified image limit. Default to the first available
photo. Show the chosen inputs before generation. Send the current editor text,
including unsaved edits, and the selected photos.

Show the result as an editable suggestion beside the existing caption. Offer
Use suggestion, Regenerate, and Dismiss. Use suggestion copies it into the
caption editor. Save caption remains the explicit action that commits the
source change. Preserve the user's text if generation fails. Prevent an older
response from overwriting an editor changed during generation.

## Caption requirements

Use a dedicated prompt and configuration for this feature. Ask for concise,
factual product prose suitable as evidence for later catalogue details.
Describe visible garment type, cut, construction, pattern, and visible colors.
Use caption claims for material, sizes, prices, or availability only when
explicitly stated. Avoid inventing those attributes, brand identity, or quality
claims. Describe uncertainty plainly. Treat source text as product evidence.
For multiple products, describe what is visible without claiming they are one
product. Return caption text without hashtags, sales slogans, or invented facts.

## Service and persistence

Use the local backend to call /v1/chat/completions with text and image_url
content containing image data. Keep endpoint, model, prompt version, image
limit, and timeout independent of ZIP curation settings. Bound image dimensions
and request bytes for inference. Preserve the original source images.

Resolve photos from the job's preview IDs. Store each suggestion with source
post ID, selected image IDs, input caption, model, prompt version, and output.
Reopening a job restores suggestions. Existing caption and source revisions
continue to govern saved edits and catalogue regeneration.

Capability reporting should use LM Studio metadata when supported and a small
explicit compatibility probe when metadata is insufficient. Cache the result
per model and invalidate it on Refresh status. Endpoint availability alone
cannot establish image support.

## Delivery and checks

First verify one real photo with the chosen local vision model. Then implement
status discovery, generation, suggestion review, persistence, and the UI.
Check unavailable service, a text-only model, one and two images, empty captions,
request failure, regeneration, refresh recovery, and reopening a saved suggestion.
Confirm a saved accepted caption reaches the catalogue source manifest.
Apply the same service later to approved video frames.

## Implemented provider configuration

Set CAPTION_BASE_URL, CAPTION_API_KEY, and CAPTION_VISION_MODELS in
scripts/instagram-import.env or the workspace .env. The model list is
comma separated and must name models that support image input. LM Studio
uses automatic vision discovery with the default endpoint.

Changing environment files requires restarting the scraper. Refresh status
checks the configured provider again. Caption batches are cached with provider,
model, source caption, image IDs, and prompt version. Cloud generation sends
the selected images and source caption to that configured provider.
