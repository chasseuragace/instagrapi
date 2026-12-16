# Image caption assistance

Caption generation uses a small provider interface so the review workflow does
not depend on one vendor's request or response format. Gemini uses its native
`generateContent` API, including `x-goog-api-key`, `inlineData` images, and
candidate/parts text responses. LM Studio and other OpenAI-compatible services
use a separate adapter. The ZIP curation LLM settings remain independent.

Choose Gemini or LM Studio from the provider selector in Review posts. The
selection is remembered in this browser. `CAPTION_PROVIDER` in
`scripts/instagram-import.env` supplies the initial selection, and
`GEMINI_API_KEY` authenticates Gemini requests. Refresh status after changing
provider availability. Gemini model discovery lists generation-capable models
in the Gemini and Gemma families; it omits model IDs that identify speech,
transcription, image generation, computer use, or robotics tasks. Set optional
`GEMINI_VISION_MODELS` to a comma-separated allowlist if you want to restrict
the picker further. LM Studio uses `LM_STUDIO_BASE_URL` or the default
`http://127.0.0.1:1234/v1` and discovers loaded vision models. For another compatible endpoint, set
`CAPTION_PROVIDER=openai-compatible`, `CAPTION_BASE_URL`, `CAPTION_API_KEY`,
and `CAPTION_VISION_MODELS`. Restart the scraper after changing its env file.

The Gemini API key and selected images are sent to Google's Gemini API when
caption generation runs. Keep the key only in the ignored local env file.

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

Capability reporting uses each provider's model metadata where available and
does not treat endpoint availability alone as proof that a model can generate.
Refresh status queries the configured provider again.

## Delivery and checks

The review UI supports unavailable service, one or two images, empty captions,
request failure, regeneration, refresh recovery, and reopening a saved suggestion.
Confirm a saved accepted caption reaches the catalogue source manifest.
Apply the same service later to approved video frames.

## Implemented provider configuration

Changing environment files requires restarting the scraper. Refresh status
checks the configured provider again. Caption batches are cached with provider,
model, source caption, image IDs, and prompt version. Cloud generation sends
the selected images and source caption to that configured provider.
