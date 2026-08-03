# Example workflow recipes

This directory intentionally starts with documented recipes rather than guessed workflow JSON. ComfyUI workflow files encode exact node class identifiers and widget ordering; checked-in examples should be exported from the final installed nodes and reopened successfully before they are treated as examples.

## 1. Catalogue smoke test — no generation

Purpose: verify installation, credential status, and catalogue source without spending money.

1. Add the OpenRouter Studio account/catalogue status node.
2. Queue it with no generation nodes attached.
3. Confirm that the catalogue reports live, cached, or bundled-snapshot data.
4. Confirm the expected snapshot floor of 38 image and 20 video models when offline.

This recipe must never require **confirm paid generation**.

## 2. Reference-guided image

Purpose: generate a model-aware image while preserving a reusable raw artifact.

1. Load one or more reference images with ordinary ComfyUI nodes.
2. Connect them to the OpenRouter Studio image generator's reference input.
3. Select the model before configuring its dynamic panel.
4. Set aspect ratio, resolution, output format, seed, and output count only when the selected endpoint advertises them.
5. For a Recraft vector-capable model, choose SVG output and keep the raw artifact path from the node metadata.
6. Review the request, turn on paid confirmation for this queue execution, and queue once.

Expected outputs: native `IMAGE` and `MASK` batches plus job/artifact metadata. SVG is retained raw and rasterized only for the ComfyUI preview.

## 3. Seedance first/last-frame video

Purpose: create a controlled transition or performance with bounded duration and output resolution.

1. Load a first frame and, optionally, a last frame.
2. Select `bytedance/seedance-2.0-fast` for lower-resolution drafts or `bytedance/seedance-2.0` when the full resolution family is needed.
3. Connect the frames to their dedicated sockets rather than generic reference sockets.
4. Choose 4–15 seconds and a supported resolution/aspect ratio.
5. Decide explicitly whether generated audio is desired. Add seed only when the selected model advertises it.
6. Keep watermark/request-key controls at provider default unless the selected endpoint requires an override.
7. Review the cost estimate, confirm this paid execution, and queue once.
8. Save both the local and provider job IDs from the output metadata.

Expected outputs after completion: native `VIDEO`, poster `IMAGE`, job IDs, metadata, and estimated/actual cost when OpenRouter supplies it.

## 4. MiniMax H3 multimodal reference video

Purpose: combine visual, motion, and audio guidance with OpenRouter's MiniMax H3 model.

1. Select `minimax/hailuo-3` — OpenRouter's MiniMax H3 identifier.
2. Choose a 5–15 second duration.
3. Use a first/last frame for hard boundary frames, or generic image/video/audio references for guidance. Avoid attaching the same asset through multiple semantic routes unless intentional.
4. When a frame image is supplied, let the frame determine aspect ratio.
5. Choose generated audio deliberately and set `aigc_watermark` only if you need to override the provider default.
6. Do not search for a seed control: the current H3 catalogue entry does not advertise seed support.
7. Confirm this paid execution and queue once.

## 5. Resume an interrupted video — no new submission

Purpose: recover a remote task after ComfyUI was stopped or polling was interrupted.

1. Add the OpenRouter Studio resume/fetch video node.
2. Enter the local UUID or OpenRouter provider job ID from the original generation.
3. Queue the resume node by itself.
4. If still processing, wait or resume later. If completed, the node downloads the existing result.

Resume must not require paid confirmation because it must not submit a new generation. OpenRouter currently exposes no video-cancel endpoint; stopping the local queue does not cancel remote work.

## Export acceptance checklist

When JSON examples are added, each file should satisfy all of the following:

- exported from the installed V3 nodes, not written by hand;
- reopened in a clean ComfyUI session without missing-node or widget-order warnings;
- contains no API key, credential path, personal prompt, job ID, or local output path;
- has **confirm paid generation** off;
- uses a model present in the bundled snapshot;
- names whether queuing it is free or paid in a visible workflow note;
- is tested without submitting a paid generation.
