<p align="center">
  <img src="assets/banner.svg" alt="OpenRouter Studio — image and video generation for ComfyUI" width="100%">
</p>

# ComfyUI OpenRouter Studio

[![CI](https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/actions/workflows/ci.yml/badge.svg)](https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/tahabahrami/ComfyUI-OpenRouter-Studio)](https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-f4b942.svg)](LICENSE)

A catalogue-driven OpenRouter image and video production suite for ComfyUI. Install it, restart ComfyUI, and paste one OpenRouter API key into the first-run connection screen. Every supported model then gets controls that follow its published capabilities instead of a single lowest-common-denominator form.

> OpenRouter Studio is an independent community integration. It is not affiliated with or endorsed by OpenRouter or Comfy Org.

OpenRouter Studio is designed for real production work: credentials never enter the workflow, every paid submission requires an explicit confirmation, video task IDs are recorded before polling, and interrupted video jobs can be resumed without paying for a duplicate generation.

## Highlights

- **Image and video in one coherent pack.** Image responses become native ComfyUI `IMAGE` and `MASK` batches; completed videos become native ComfyUI `VIDEO` values with a poster frame.
- **Live catalogue, offline-safe.** At startup the pack merges OpenRouter's live media catalogue with a bundled snapshot. The current snapshot, captured 2026-08-03, contains **38 image models and 20 video models**.
- **Model-specific controls.** Resolution, aspect ratio, duration, audio, seed, reference limits, output format, quality, background, compression, and provider passthrough fields appear only where relevant.
- **Serious reference support.** Images can be used as image-generation references or video first/last frames. Models whose declared input architecture supports them can also accept image, video, and audio references.
- **Provider-aware routing.** A specific OpenRouter provider endpoint can be selected while preserving the distinction between routing tags and provider-option slugs.
- **Safe advanced mode.** Friendly typed controls cover documented special parameters. A raw JSON escape hatch remains available, with strict allowlist validation enabled by default.
- **Native vector preservation.** SVG outputs, including Recraft vector results, are saved as raw `.svg` artifacts and rasterized with `resvg-py` for ComfyUI preview.
- **Durable job history.** A private SQLite ledger stores local and provider job IDs, prompt and request hashes, status, output path, and estimated/actual cost when available. Prompt text and embedded reference bytes are not written to the ledger.

## Video model spotlight

| OpenRouter model | What the catalogue exposes |
|---|---|
| `minimax/hailuo-3` | **MiniMax H3** (not Higgsfield): 2K, 5–15 seconds, six aspect ratios, first/last frames, multimodal references, native audio, and `aigc_watermark` provider control. |
| `bytedance/seedance-2.0` | 480p through 4K, 4–15 seconds, seven aspect ratios, first/last frames, image/video/audio references, generated audio, seed, watermark, and request-key controls. |
| `bytedance/seedance-2.0-fast` | Seedance 2 Fast: the same reference-oriented workflow at 480p or 720p, with its own lower published video-token price. |

The catalogue also drives all other currently advertised OpenRouter image and video models. Availability, prices, capabilities, and provider endpoints can change upstream; refresh the catalogue before making an important production decision.

## Installation

You need only ComfyUI and one [OpenRouter API key](https://openrouter.ai/settings/keys). No key belongs in a workflow, config node, or command.

OpenRouter Studio requires ComfyUI 0.28.0 or newer. Manager will show the compatibility requirement before installation.

### ComfyUI Manager — recommended

1. Open **Manager** in ComfyUI.
2. Search node packs for **OpenRouter Studio** and select **Install**.
3. Restart ComfyUI. The “One key. The whole studio.” screen opens automatically.
4. Paste your own OpenRouter key and select **Connect OpenRouter**. Saving it creates no generation and no charge.

That is all; no model downloads are required. Manager also handles future updates. If the first-run screen is dismissed, use **Add your API key** at the bottom-right of ComfyUI or right-click any OpenRouter Studio node and choose **Set up OpenRouter API key**.

### Release ZIP — no Git required

1. **Download and unzip** the [latest GitHub release](https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/releases/latest) anywhere.
2. **Double-click the installer for your computer:**

   - macOS: `setup_mac.command`
   - Windows: `setup_windows.bat`

   The installer finds common Desktop, portable, and source-checkout locations, uses ComfyUI's own Python, installs the pack safely, and pauses so you can read the result. It does not ask for or receive your key. On Windows Portable and common ComfyUI Desktop layouts, the launcher can use ComfyUI's bundled Python even when system Python is not installed.
3. **Restart ComfyUI.** The “One key. The whole studio.” screen opens automatically. Paste the key and select **Connect OpenRouter**. Saving it creates no generation and no charge.

That is the complete local setup. Add one of the four nodes under **OpenRouter Studio** when you are ready to create. If you dismiss the first-run screen, use the persistent **Add your API key** button at the bottom-right of ComfyUI. You can also right-click any OpenRouter Studio node and choose **Set up OpenRouter API key**.

### Terminal fallback

If double-clicking is unavailable, open a terminal in this folder and run:

```bash
python3 scripts/quick_setup.py
```

On Windows, use `py scripts\quick_setup.py`. This terminal version can also request the key with hidden input; pasted characters intentionally do not appear on screen.

The wizard submits no generation and never prints the API key. It will not overwrite a conflicting `custom_nodes/ComfyUI-OpenRouter-Studio` directory. If automatic discovery chooses the wrong installation, specify it explicitly:

```bash
python3 scripts/quick_setup.py --comfy-root /path/to/ComfyUI
```

Useful safety and automation options include `--dry-run`, `--skip-key`, `--skip-dependencies`, `--python /path/to/python`, `--user-dir /path/to/user`, and `--install-method symlink`. See them all with `python3 scripts/quick_setup.py --help`.

### Updating

Manager users can select **Update** on the OpenRouter Studio node pack. The ZIP installer deliberately does not overwrite an existing node folder. Manual-install users should read the release notes, back up or rename the old folder, install the new release, and restart ComfyUI. Credentials and the video-job ledger live in ComfyUI's user directory rather than the node folder, but keeping an ordinary backup is still recommended.

### Manual install

Clone or copy the repository to `<ComfyUI>/custom_nodes/ComfyUI-OpenRouter-Studio`, install `requirements.txt` with the same Python executable that launches ComfyUI, and restart. Use the local first-run screen, or run `python3 scripts/quick_setup.py --skip-dependencies` for terminal-only key setup. Never replace an existing directory without inspecting it first.

## Configure or share your OpenRouter key

The double-click installers leave the key for ComfyUI's local first-run screen. If no key is already configured, the terminal wizard asks for it automatically. To configure only the credential later, rerun the terminal wizard without reinstalling dependencies:

```bash
python3 scripts/quick_setup.py --skip-dependencies
```

Alternatively, set `OPENROUTER_API_KEY` in the environment that starts ComfyUI. The environment variable has priority over the stored file.

If another trusted local tool already owns a mode-`0600` OpenRouter key file, reference it without copying the secret:

```bash
python3 scripts/quick_setup.py --skip-dependencies \
  --shared-key-file /absolute/path/to/existing-openrouter-key
```

The setup command validates file type, ownership, permissions, and size using metadata, then stores only the absolute path. Studio reads the protected file when checking credential status or authenticating a request. Symlinks and group/world-readable files are rejected.

Never paste an API key into a node widget, prompt, workflow JSON, screenshot, or bug report. When Studio stores a key or shared-file reference, its private configuration is located at:

```text
<ComfyUI user directory>/__openrouter_studio/credentials.json
```

On macOS and Linux the pack refuses to read that file if group or other users have access. Repair its permissions with `chmod 600 <path>`.

Optional environment variables:

| Variable | Purpose |
|---|---|
| `OPENROUTER_APP_TITLE` | Attribution title sent to OpenRouter; defaults to `ComfyUI OpenRouter Studio`. |
| `OPENROUTER_APP_REFERER` | Optional attribution URL sent as `HTTP-Referer`. |
| `OPENROUTER_STUDIO_DATA_DIR` | Overrides the private data directory for credentials, catalogue cache, and ledger. |
| `OPENROUTER_STUDIO_OFFLINE=1` | Skips live catalogue fetches and uses cache/snapshot data. Generation still needs network access. |

## First generation

1. Add `OpenRouter Studio · Image` or `OpenRouter Studio · Video`. Recovery and diagnostics use `OpenRouter Studio · Resume Video` and `OpenRouter Studio · Status`.
2. Select the model first. Its model panel will repopulate with the exact normalized and provider-specific options known for that model.
3. Add a prompt and any references. Leave a control at **provider default** unless you need to override it.
4. Review provider routing, resolution/duration, generated-audio choice, and any displayed cost estimate.
5. Turn on **confirm paid generation** only for the queue run you intend to purchase, then queue the workflow.

The confirmation control defaults to off. Catalogue browsing, status checks, and resuming an already-submitted video are read-only operations and do not create a new paid task.

## Billing and retry semantics

OpenRouter image generation is a paid synchronous request. Video generation is a paid asynchronous task. OpenRouter Studio deliberately does **not** retry either generation `POST`, because OpenRouter does not document an idempotency contract for these endpoints and an automatic retry could buy a duplicate result.

Read-only status polling and completed-media downloads use bounded retries for transient failures. Cost shown before generation is an estimate from current catalogue SKUs, not a quote; provider billing remains authoritative.

For video:

- The provider job ID is committed to the local ledger immediately after OpenRouter accepts the task.
- Cancelling or interrupting ComfyUI stops local polling only. **OpenRouter currently publishes no remote video-cancel endpoint**, so the remote task may continue and may still be billed.
- Use the resume/fetch node with either the local job ID or OpenRouter provider job ID. It polls and downloads the existing task; it does not resubmit generation.
- If the original submission fails before OpenRouter returns a definitive response, the ledger marks it as an ambiguous submission instead of silently retrying.

See [Security and recovery](docs/SECURITY_AND_RECOVERY.md) before running long or expensive jobs.

## Catalogue and special parameters

The normalized OpenRouter fields are rendered as typed controls. Provider passthrough controls are added from each selected endpoint's live allowlist. Examples include:

- FLUX steps, guidance, and safety tolerance
- Krea creativity, intensity, complexity, movement, styles, and moodboards
- Recraft style, controls, and text layout
- OpenAI moderation
- Gemini cached content
- Kling negative prompt and CFG scale
- MiniMax prompt optimizer and fast pretreatment
- Runway content moderation and keyframes
- Seedance watermark and request key
- Google Veo person generation, negative prompt, conditioning scale, and prompt enhancement

OpenRouter's image and video provider-option envelopes differ. The pack handles that distinction for you. See [Catalogue and parameters](docs/CATALOG_AND_PARAMETERS.md) for the routing model, validation policy, and snapshot refresh workflow.

## Outputs and local state

Generated artifacts are stored under:

```text
<ComfyUI output directory>/openrouter_studio/
```

Private operational state is stored under:

```text
<ComfyUI user directory>/__openrouter_studio/
├── catalog_cache.json
├── credentials.json
└── jobs.sqlite3
```

Raw generated files are retained where possible. Raster results can be batched even when their dimensions differ: each image is placed at the top-left of a transparent canvas matching the largest result, and the corresponding alpha-derived mask marks transparent padding.

## Privacy notes

- Workflows contain model settings and prompts, but never the API key managed by this pack.
- The ledger stores hashes and redacted summaries, not raw prompts or base64 reference payloads.
- Reference media is encoded locally and sent to OpenRouter only when a confirmed generation is queued.
- OpenRouter's video-generation guide states that video generation is not Zero Data Retention eligible. Apply your own privacy and rights policy before uploading people, client material, or confidential assets.

## Troubleshooting

**The nodes do not appear.** Check ComfyUI's startup log, confirm the symlink/copy is inside the active `custom_nodes` directory, install dependencies with ComfyUI's own Python, and restart.

**The wizard found the wrong ComfyUI.** Re-run it with `--comfy-root /exact/path/to/ComfyUI`. If your launcher uses a nonstandard user directory, add `--user-dir /exact/path/to/user`.

**Windows says `python` is not recognized.** Try `py scripts\quick_setup.py`. For a portable install, you can also launch the script with its bundled `python_embeded\python.exe`.

**The credential file is “too permissive.”** Run `chmod 600` on the exact path in the error message. Do not work around this by moving the key into a workflow.

**A model or option is missing.** Right-click any OpenRouter Studio node and choose **Refresh OpenRouter catalogue**. If OpenRouter is temporarily unavailable, the pack intentionally falls back to its last cache and then its bundled snapshot; the UI should report which source is active.

**An SVG generated but preview failed.** The raw SVG should still be in the output directory. Re-run Quick Setup with `--skip-key`, then restart ComfyUI.

**ComfyUI was interrupted while polling a video.** Resume by job ID. Do not queue a second generation unless you have checked that the first provider task failed definitively.

## Refresh the bundled snapshot

Maintainers can capture current models, endpoint metadata, provider tags/slugs, passthrough allowlists, and video input architectures from the repository root with:

```bash
/path/to/comfy-python scripts/update_catalog.py
```

This is a read-only catalogue operation; it does not submit a generation. Review the resulting diff because upstream model capabilities and pricing are mutable.

## Design documents

- [Catalogue and parameters](docs/CATALOG_AND_PARAMETERS.md)
- [Security, billing, and recovery](docs/SECURITY_AND_RECOVERY.md)
- [Example workflow recipes](examples/README.md)
- [Comfy Registry release checklist](docs/REGISTRY_RELEASE.md)

## Upstream documentation

- [OpenRouter image generation](https://openrouter.ai/docs/guides/overview/multimodal/image-generation)
- [OpenRouter video generation](https://openrouter.ai/docs/guides/overview/multimodal/video-generation)
- [OpenRouter provider-specific video options](https://openrouter.ai/docs/cookbook/video-generation/provider-specific-video-options)
- [ComfyUI V3 custom-node migration](https://docs.comfy.org/custom-nodes/v3_migration)

## License

MIT. See [LICENSE](LICENSE).

OpenRouter, ComfyUI, and model/provider names belong to their respective owners.
