# Changelog

All notable changes to ComfyUI OpenRouter Studio are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses semantic versioning.

## [Unreleased]

## [0.3.0] - 2026-08-04

### Added

- Easy Studio Mode with focused image/video creation and non-generating Open in Canvas flow.
- Visual Model Explorer with catalogue search, capability filters, favorites, recents, pricing-unit-safe summaries, and deterministic Auto selection.
- Six server-defined Techniques that materialize full editable subgraphs, including declared image, poster, and video outputs.
- Job & Asset Center with visual history, scoped resume/open actions, local uploads, job-to-asset import, drag/drop, and a private SQLite-backed asset store.
- Non-destructive crop/layer/outpaint/mask-preparation workspace plus a native Asset node that exposes saved images and masks to ComfyUI.
- Same-origin local asset routes with bounded image decoding, safe metadata projection, artifact containment, and confirmed deletion.
- Reference Inspector with before/after views and privacy-safe local evidence for attached assets, request encoding, and recorded OpenRouter responses; it never claims how strongly a model used a reference.

### Changed

- Studio Create uses ComfyUI partial execution targets so unrelated output branches are never queued by the beginner workflow.
- Model/technique values are validated against live child combo options; incompatible requested settings remain at a surfaced model default.
- Job pricing cards prefer primary generation/output SKUs and no longer rank incompatible billing units as if they were comparable.
- Image references now keep visible selection order, show numbered badges, and accept local `@image_refN` shortcuts that compile to ordinary numbered prompt language.

### Fixed

- Blank image prompts are blocked before workflow submission with an actionable explanation that references do not replace instructions.
- Exact duplicate image references are collapsed before provider validation and upload, preventing accidental duplicate reference charges.
- Video references use either general guidance inputs or explicit first/last-frame inputs, so strict requests never mix incompatible provider modes.
- Leaving the prompt field no longer replaces Create or Open in Canvas before the user's first click can fire.

### Security

- Uploaded assets are size/pixel bounded before decode, reject symlink traversal and private metadata, preserve displayed EXIF orientation, and keep transparent mask pixels unselected.
- Public job history maps free-form provider failures to stable local messages so echoed prompts, URLs, paths, or embedded media cannot leak through the Studio API.

## [0.2.0] - 2026-08-03

### Changed

- Image and video nodes now submit directly to OpenRouter when queued, with no separate run-control widget.
- Simplified the first-run screen, setup output, user documentation, examples, and Registry banner around the direct queue behavior.
- Workflows saved with `0.1.0` should recreate existing Image and Video nodes once after upgrading because their serialized widget layout changed.

## [0.1.0] - 2026-08-03

### Added

- ComfyUI V3 image, video, resume/fetch, and account/catalogue node suite.
- Dynamic model panels driven by normalized and endpoint-specific OpenRouter metadata.
- Friendly controls for documented provider passthrough parameters plus a strict raw-JSON escape hatch.
- Local reference conversion for ComfyUI image, video, and audio values.
- Raw SVG artifact preservation with `resvg-py` preview rasterization.
- Native ComfyUI image/mask batching and video/poster outputs.
- Secure BYOK configuration through environment variables or a mode-`0600` server-side credential file.
- Direct image and video generation with non-retrying generation submissions.
- Persistent SQLite video-job ledger and resume semantics for interrupted polling.
- Live catalogue refresh with cache and bundled-snapshot fallbacks.
- Bundled 2026-08-03 snapshot containing 38 image and 20 video models.
- Catalogue coverage for MiniMax H3, Seedance 2.0, and Seedance 2.0 Fast.
- Installation, parameter-model, security, recovery, and example-recipe documentation.
- Cross-platform `scripts/quick_setup.py` fallback installer with bounded ComfyUI discovery, active-Python and user-directory detection, safe existing-install reuse, non-destructive copy/symlink modes, dependency installation, hidden credential input, and dry-run/override options.
- Three-step quick-install documentation and a ComfyUI Manager installation path.
- Registry publication checklist covering publisher ownership, public metadata, clean-install verification, secret scanning, and post-publication Manager instructions.
- Optional macOS and Windows double-click launchers that invoke the same terminal wizard without passing credentials through process arguments.
- Accessible first-run “One key. The whole studio.” connection screen with automatic launch, a persistent setup button, keyboard focus management, reduced-motion and forced-colors support, and secure replace/disconnect flows.
- Double-click installers that leave credential entry to the simpler local first-run screen after restart.

### Security

- API keys are excluded from node inputs and workflow serialization.
- Stored credentials fail closed when Unix file permissions are too broad.
- Prompt text and embedded reference bytes are redacted from the local ledger.
- Generation `POST` requests are never retried automatically.
- Browser credential changes are restricted to same-origin loopback ComfyUI requests, use bounded JSON bodies and explicit replacement/deletion intent, never echo the key, and never trigger provider traffic or generation.

### Known upstream limitations

- OpenRouter does not currently publish a remote video cancellation endpoint; local interruption stops polling only.
- Video generation is not Zero Data Retention eligible according to OpenRouter's video guide.
- Cost calculations are catalogue-derived estimates and are not provider quotes.

[Unreleased]: https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/releases/tag/v0.1.0
