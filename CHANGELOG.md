# Changelog

All notable changes to ComfyUI OpenRouter Studio are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses semantic versioning.

## [Unreleased]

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

[Unreleased]: https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/releases/tag/v0.1.0
