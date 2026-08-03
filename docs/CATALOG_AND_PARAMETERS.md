# Catalogue and parameter model

OpenRouter Studio treats the OpenRouter media catalogue as executable metadata. A selected model determines what the UI exposes, what the request validator accepts, how provider options are nested, and which cost estimator is applicable.

## Catalogue lifecycle

The resolver uses three layers, in order:

1. **Live OpenRouter catalogue** — fetched from the public image and video model endpoints.
2. **Last-known cache** — written under the private OpenRouter Studio data directory after a successful live refresh.
3. **Bundled snapshot** — committed with the pack so nodes remain usable when the catalogue is temporarily unavailable.

Live entries are merged with richer endpoint metadata from the bundled snapshot. A model removed upstream is retained as a deprecated tombstone so an older workflow can still deserialize and explain what changed rather than becoming an unknown widget value.

The snapshot captured 2026-08-03 contains 38 image models and 20 video models. That is a dated compatibility floor, not a promise of current provider availability.

Set `OPENROUTER_STUDIO_OFFLINE=1` to avoid the live catalogue lookup. This does not make generation offline; it only makes model discovery deterministic.

## Normalized image controls

The image catalogue can advertise typed descriptors for:

- `aspect_ratio`
- `resolution`
- `n`
- `input_references`
- `seed`
- `quality`
- `background`
- `output_format`
- `output_compression`

Enum values and numeric ranges are validated against the selected model. Endpoint metadata can be narrower than the model-wide union. When a provider route is selected, the endpoint-effective capabilities should win; for example, one provider may expose a resolution that another provider for the same model does not.

## Normalized video controls

The video catalogue can advertise:

- exact sizes and/or resolution plus aspect-ratio combinations
- duration values
- generated audio capability
- deterministic seed capability
- first-frame and last-frame support
- accepted input modalities through the model architecture
- provider price SKUs

Exact `size` takes precedence over `resolution` plus `aspect_ratio`. A frame-conditioned MiniMax H3 request omits the normalized aspect ratio because the supplied frame defines it. Strict validation rejects impossible combinations before a paid submission.

## References

Image generation sends reference images as OpenRouter `input_references`. Video generation distinguishes:

- **frame images** — first and/or last frame constraints;
- **image references** — subject, style, identity, or composition guidance;
- **video references** — motion or temporal guidance;
- **audio references** — performance or sound guidance.

The selected model's declared input architecture controls which reference sockets are useful. Models may also impose combined reference-count or pairing constraints. OpenRouter Studio validates known limits conservatively; upstream rejection remains possible when a provider introduces a new undocumented rule.

## Provider routing is not provider configuration

OpenRouter uses related but distinct identifiers:

- a **provider tag** chooses a route through `provider.only`;
- a **provider slug** keys the endpoint's provider-specific options.

The pack records both and resolves the selected route to its option slug. It does not assume they are always identical.

The request shapes also differ by media type:

```json
{
  "provider": {
    "only": ["image-provider-tag"],
    "options": {
      "image-provider-slug": {
        "documented_image_option": true
      }
    }
  }
}
```

```json
{
  "provider": {
    "only": ["video-provider-tag"],
    "options": {
      "video-provider-slug": {
        "parameters": {
          "documented_video_option": true
        }
      }
    }
  }
}
```

The UI's friendly controls are converted into these envelopes automatically.

## Special parameters and raw JSON

OpenRouter often publishes an allowlisted passthrough name without a complete JSON schema or stable numeric range. OpenRouter Studio therefore uses two tiers:

1. **Typed controls** for parameters whose semantics are sufficiently documented.
2. **Raw provider JSON** for advanced or newly introduced parameters.

With strict validation enabled, raw parameter names must exist in the selected model/endpoint allowlist. Strict validation cannot prove that an undocumented value has the provider's expected type or range, so provider errors can still occur. Disabling strict mode is an expert escape hatch and may send options OpenRouter or the provider rejects.

Leave an option at `provider default` when you do not need to override it. Explicit defaults can behave differently as providers evolve.

## Model-specific examples

### MiniMax H3

OpenRouter identifies H3 as `minimax/hailuo-3`. It is MiniMax H3, not a Higgsfield model. The 2026-08-03 snapshot advertises 2K output; 5–15 second durations; `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, and `9:16`; first/last frames; text/image/video/audio input architecture; generated audio; and the `aigc_watermark` passthrough. Seed is not advertised.

### Seedance 2.0

`bytedance/seedance-2.0` advertises 480p, 720p, 1080p, and 4K; 4–15 seconds; seven aspect ratios; first/last frames; multimodal references; generated audio; and seed. `bytedance/seedance-2.0-fast` advertises the same duration and aspect-ratio families at 480p or 720p.

Seedance pricing is token-based in the snapshot. The estimator uses:

```text
(width × height × duration_seconds × 24 / 1024) × video_token_rate
```

This is only an estimate. The selected route, provider policy, audio, upstream price changes, or request details can affect authoritative billing.

## Refresh procedure

Run `scripts/update_catalog.py` with ComfyUI's Python. The script performs only public `GET` requests and rewrites `snapshots/catalog.json` with models, endpoint details, provider tags and slugs, passthrough allowlists, and video architectures.

Before committing a refreshed snapshot:

1. Confirm image and video model counts are nonzero.
2. Inspect H3, Seedance 2, and Seedance 2 Fast metadata.
3. Compare provider tags/slugs and endpoint-specific capabilities.
4. Review pricing changes separately from capability changes.
5. Run the local payload and catalogue tests without an API key.

Never use a paid generation as a catalogue-refresh test.
