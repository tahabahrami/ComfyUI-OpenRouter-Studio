from __future__ import annotations

import asyncio
import json
import re
import time
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import torch
from comfy_api.latest import InputImpl, io as IO

from .catalog import (
    get_catalog,
    model_by_id,
    models,
    passthrough_parameters,
    provider_slug_for_route,
    provider_tags,
)
from .client import OpenRouterAPIError, OpenRouterClient, await_interruptibly
from .config import key_status
from .ledger import create_job, get_job, update_job
from .media import (
    artifacts_json,
    audio_to_wav_data_url,
    decode_image_response,
    image_tensors_to_data_urls,
    output_directory,
    unique_output_stem,
    video_poster,
    video_to_mp4_data_url,
)
from .payloads import (
    build_image_payload,
    build_video_payload,
    compact_metadata,
    estimate_video_cost,
    redact_payload,
)
from .specs import (
    DEFAULT_SENTINEL,
    build_provider_payload,
    parse_provider_json,
    parse_special_values,
    spec_for,
    special_input_id,
)
from .studio_assets import get_asset, load_asset_image, load_asset_mask, public_asset


CATEGORY_IMAGE = "OpenRouter Studio/Image"
CATEGORY_VIDEO = "OpenRouter Studio/Video"
CATEGORY_ASSETS = "OpenRouter Studio/Assets"
CATEGORY_SYSTEM = "OpenRouter Studio/System"
AUTOMATIC_PROVIDER = "automatic routing"
MAX_VIDEO_REFERENCE_IMAGES = 9
MAX_VIDEO_REFERENCE_VIDEOS = 3
MAX_VIDEO_REFERENCE_AUDIO = 3
TERMINAL_VIDEO_STATUSES = {"completed", "failed", "cancelled", "expired"}
MAX_STUDIO_REFERENCE_MANIFEST_ITEMS = 16
MAX_STUDIO_REFERENCE_MANIFEST_CHARS = 16_384
_STUDIO_REFERENCE_ROLES = {
    "auto",
    "character",
    "composition",
    "context",
    "first_frame",
    "last_frame",
    "lighting",
    "product",
    "style",
    "subject",
}
_STUDIO_REFERENCE_MENTIONS = {"explicit", "guided", "context"}
_STUDIO_REFERENCE_INPUT_SLOTS = {
    "first_frame",
    "input_references",
    "last_frame",
    "reference_audio",
    "reference_audios",
    "reference_image",
    "reference_images",
    "reference_video",
    "reference_videos",
}
_STUDIO_REFERENCE_ASSET_ID = re.compile(
    r"\A[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z"
)
_STUDIO_REFERENCE_NUMBERED_SLOT = re.compile(
    r"\Areference_(?:image|video|audio)s?_\d{1,2}\Z"
)


def _sanitize_studio_reference_manifest(value: str) -> list[dict[str, Any]]:
    """Parse the local Studio reference manifest into a small safe allowlist.

    The manifest exists only to explain locally connected assets in the Studio UI.
    It is deliberately not provider input, and malformed or unexpected data is
    discarded instead of being copied into the ledger.
    """

    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > MAX_STUDIO_REFERENCE_MANIFEST_CHARS
    ):
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []

    sanitized: list[dict[str, Any]] = []
    seen_ordinals: set[int] = set()
    # Bound parsing work as well as the stored result. Invalid rows cannot push an
    # unbounded amount of user-controlled data through the sanitizer.
    for raw in parsed[: MAX_STUDIO_REFERENCE_MANIFEST_ITEMS * 4]:
        if len(sanitized) >= MAX_STUDIO_REFERENCE_MANIFEST_ITEMS:
            break
        if not isinstance(raw, dict):
            continue
        ordinal = raw.get("ordinal")
        if (
            isinstance(ordinal, bool)
            or not isinstance(ordinal, int)
            or not 1 <= ordinal <= MAX_STUDIO_REFERENCE_MANIFEST_ITEMS
            or ordinal in seen_ordinals
        ):
            continue

        item: dict[str, Any] = {"ordinal": ordinal}
        asset_id = raw.get("asset_id")
        if isinstance(asset_id, str):
            asset_id = asset_id.strip()
            if _STUDIO_REFERENCE_ASSET_ID.fullmatch(asset_id):
                item["asset_id"] = asset_id

        role = raw.get("role")
        if isinstance(role, str) and role.strip().lower() in _STUDIO_REFERENCE_ROLES:
            item["role"] = role.strip().lower()

        mention = raw.get("mention")
        if isinstance(mention, str) and mention.strip().lower() in _STUDIO_REFERENCE_MENTIONS:
            item["mention"] = mention.strip().lower()

        input_slot = raw.get("input_slot")
        if isinstance(input_slot, str):
            input_slot = input_slot.strip().lower()
            if (
                input_slot in _STUDIO_REFERENCE_INPUT_SLOTS
                or _STUDIO_REFERENCE_NUMBERED_SLOT.fullmatch(input_slot)
            ):
                item["input_slot"] = input_slot

        # An ordinal by itself carries no useful Inspector context.
        if len(item) == 1:
            continue
        sanitized.append(item)
        seen_ordinals.add(ordinal)
    return sanitized


def _local_request_summary(
    payload: dict[str, Any], studio_reference_manifest: str
) -> dict[str, Any]:
    """Build a redacted ledger summary with optional local-only Studio context."""

    summary = redact_payload(payload)
    manifest = _sanitize_studio_reference_manifest(studio_reference_manifest)
    if manifest:
        summary["studio_reference_manifest"] = manifest
    return summary


def _preferred(options: list[Any], *preferences: Any) -> Any:
    for value in preferences:
        if value in options:
            return value
    return options[0]


def _sorted_models(media_type: str) -> list[dict[str, Any]]:
    priority = {
        "minimax/hailuo-3": 0,
        "bytedance/seedance-2.0": 1,
        "bytedance/seedance-2.0-fast": 2,
    }
    return sorted(
        models(media_type),
        key=lambda item: (
            bool(item.get("deprecated")),
            priority.get(str(item.get("id")), 100),
            str(item.get("name") or item.get("id") or "").lower(),
        ),
    )


def _enum_input(
    input_id: str,
    values: list[Any],
    *,
    display_name: str | None = None,
    default: Any | None = None,
    tooltip: str | None = None,
    advanced: bool = False,
) -> IO.Combo.Input:
    options = list(values)
    if not options:
        options = [DEFAULT_SENTINEL]
    if default is None or default not in options:
        default = options[0]
    return IO.Combo.Input(
        input_id,
        options=options,
        display_name=display_name,
        default=default,
        tooltip=tooltip,
        advanced=advanced,
    )


def _special_input(parameter: str) -> IO.Input:
    spec = spec_for(parameter)
    input_id = special_input_id(parameter)
    common = {
        "display_name": parameter,
        "tooltip": spec.get("description"),
        "advanced": True,
    }
    kind = spec.get("kind")
    if kind == "tri_bool":
        return _enum_input(
            input_id,
            [DEFAULT_SENTINEL, "true", "false"],
            default=DEFAULT_SENTINEL,
            **common,
        )
    if kind in {"enum", "content_moderation"}:
        return _enum_input(
            input_id,
            [DEFAULT_SENTINEL, *(spec.get("options") or [])],
            default=DEFAULT_SENTINEL,
            **common,
        )
    if kind == "float_sentinel":
        return IO.Float.Input(
            input_id,
            default=float(spec.get("sentinel", -1.0)),
            min=float(spec.get("min", -1.0)),
            max=float(spec.get("max", 100.0)),
            step=float(spec.get("step", 0.01)),
            **common,
        )
    if kind == "int_sentinel":
        return IO.Int.Input(
            input_id,
            default=int(spec.get("sentinel", -1)),
            min=int(spec.get("min", -1)),
            max=int(spec.get("max", 2_147_483_647)),
            step=1,
            **common,
        )
    multiline = bool(spec.get("multiline")) or kind == "json"
    placeholder = "Valid JSON; blank leaves the provider default" if kind in {"json", "json_scalar"} else None
    return IO.String.Input(
        input_id,
        default="",
        multiline=multiline,
        placeholder=placeholder,
        **common,
    )


def _provider_inputs(model: dict[str, Any], *, media_type: str) -> list[IO.Input]:
    tags = provider_tags(model)
    inputs: list[IO.Input] = []
    if media_type == "image" and tags:
        inputs.extend(
            [
                _enum_input(
                    "provider_route",
                    [AUTOMATIC_PROVIDER, *tags],
                    default=AUTOMATIC_PROVIDER,
                    display_name="provider endpoint",
                    tooltip=(
                        "Pin a provider endpoint. Automatic routing lets OpenRouter select an "
                        "endpoint that supports the requested controls."
                    ),
                    advanced=True,
                ),
                _enum_input(
                    "allow_fallbacks",
                    [DEFAULT_SENTINEL, "true", "false"],
                    default=DEFAULT_SENTINEL,
                    tooltip="OpenRouter image-routing fallback policy.",
                    advanced=True,
                ),
                _enum_input(
                    "provider_sort",
                    [DEFAULT_SENTINEL, "price", "throughput", "latency"],
                    default=DEFAULT_SENTINEL,
                    tooltip="OpenRouter image-routing sort strategy.",
                    advanced=True,
                ),
            ]
        )
    for parameter in passthrough_parameters(model):
        inputs.append(_special_input(parameter))
    inputs.append(
        IO.String.Input(
            "provider_options_json",
            display_name="provider options JSON",
            default="",
            multiline=True,
            advanced=True,
            placeholder='Example: {"steps": 28}',
            tooltip=(
                "Escape hatch for live allowlisted provider parameters. Friendly controls win "
                "on conflicts. In strict mode, unknown keys are rejected before submission."
            ),
        )
    )
    return inputs


def _image_model_inputs(model: dict[str, Any]) -> list[IO.Input]:
    supported = model.get("supported_parameters") or {}
    inputs: list[IO.Input] = [
        IO.String.Input(
            "prompt",
            display_name="prompt (required)",
            default="",
            multiline=True,
            dynamic_prompts=True,
            placeholder="Required — describe what to create or change from the references",
            tooltip=(
                "Required even when references are connected. Refer to them as the first/second "
                "reference image, or use the Studio shortcuts @image_ref1, @image_ref2, and so on. "
                "Shortcuts become ordinary numbered language before submission. The prompt is "
                "hashed, not stored, in the local ledger."
            ),
        ),
        IO.String.Input(
            "size",
            display_name="exact size / tier",
            default="",
            placeholder="2048x2048 or 2K (optional)",
            advanced=True,
            tooltip=(
                "OpenRouter size shorthand. Explicit WIDTHxHEIGHT is authoritative and suppresses "
                "resolution/aspect ratio in the request."
            ),
        ),
    ]
    for field, label in (
        ("resolution", "resolution"),
        ("aspect_ratio", "aspect ratio"),
        ("quality", "quality"),
        ("output_format", "output format"),
        ("background", "background"),
    ):
        descriptor = supported.get(field)
        if isinstance(descriptor, dict) and descriptor.get("type") == "enum":
            inputs.append(
                _enum_input(
                    field,
                    [DEFAULT_SENTINEL, *(descriptor.get("values") or [])],
                    display_name=label,
                    default=DEFAULT_SENTINEL,
                    tooltip=f"Values advertised by this model's OpenRouter image catalogue entry.",
                )
            )

    n_descriptor = supported.get("n")
    n_min = int(n_descriptor.get("min", 1)) if isinstance(n_descriptor, dict) else 1
    n_max = int(n_descriptor.get("max", 1)) if isinstance(n_descriptor, dict) else 1
    inputs.append(
        IO.Int.Input(
            "n",
            display_name="image count",
            default=max(1, n_min),
            min=n_min,
            max=n_max,
            step=1,
            tooltip="Exact model-advertised output count range.",
        )
    )

    compression = supported.get("output_compression")
    if isinstance(compression, dict):
        inputs.append(
            IO.Int.Input(
                "output_compression",
                default=-1,
                min=-1,
                max=int(compression.get("max", 100)),
                step=1,
                advanced=True,
                tooltip="0–100 for JPEG/WebP; -1 leaves the provider default.",
            )
        )
    if "seed" in supported:
        inputs.append(
            IO.Int.Input(
                "seed",
                default=-1,
                min=-1,
                max=2_147_483_647,
                step=1,
                advanced=True,
                tooltip="Deterministic seed where supported; -1 omits it.",
            )
        )

    reference_descriptor = supported.get("input_references")
    reference_max = int(reference_descriptor.get("max", 0)) if isinstance(reference_descriptor, dict) else 0
    if reference_max > 0:
        inputs.append(
            IO.Autogrow.Input(
                "reference_images",
                template=IO.Autogrow.TemplateNames(
                    IO.Image.Input("image"),
                    names=[f"reference_{index}" for index in range(1, reference_max + 1)],
                    min=0,
                ),
                tooltip=(
                    f"Optional ordered image references; this endpoint advertises up to {reference_max}. "
                    "reference_1 is the first image, reference_2 is the second, and exact duplicates "
                    "are sent once. No provider-side @ ID is required."
                ),
            )
        )
    inputs.extend(_provider_inputs(model, media_type="image"))
    return inputs


def _video_model_inputs(model: dict[str, Any]) -> list[IO.Input]:
    model_id = str(model.get("id"))
    durations = [int(value) for value in (model.get("supported_durations") or [])]
    resolutions = [str(value) for value in (model.get("supported_resolutions") or [])]
    ratios = [str(value) for value in (model.get("supported_aspect_ratios") or [])]
    sizes = [str(value) for value in (model.get("supported_sizes") or [])]
    frames = [str(value) for value in (model.get("supported_frame_images") or [])]
    modalities = set((model.get("architecture") or {}).get("input_modalities") or [])

    prompt_limit = 10_000
    if model_id == "minimax/hailuo-3":
        prompt_limit = 7_000
    elif model_id == "minimax/hailuo-2.3":
        prompt_limit = 2_000
    elif model_id == "alibaba/wan-2.7":
        prompt_limit = 5_000

    inputs: list[IO.Input] = [
        IO.String.Input(
            "prompt",
            default="",
            multiline=True,
            dynamic_prompts=True,
            tooltip=f"Video direction, up to {prompt_limit:,} characters for this model.",
        )
    ]
    if durations:
        inputs.append(
            _enum_input(
                "duration",
                durations,
                default=min(durations),
                tooltip="Exact durations currently advertised by OpenRouter for this model.",
            )
        )
    else:
        inputs.append(
            IO.Int.Input(
                "duration",
                default=0,
                min=0,
                max=60,
                step=1,
                tooltip="Seconds; 0 leaves the provider default because no exact list is advertised.",
            )
        )
    if sizes:
        inputs.append(
            _enum_input(
                "size",
                [DEFAULT_SENTINEL, *sizes],
                default=DEFAULT_SENTINEL,
                display_name="exact pixel size",
                tooltip="Exact size overrides resolution and aspect ratio.",
                advanced=True,
            )
        )
    if resolutions:
        inputs.append(
            _enum_input(
                "resolution",
                resolutions,
                default=_preferred(resolutions, "480p", "720p", "768p", "1080p", "1K", "2K", "4K"),
                tooltip="Exact resolutions currently advertised by OpenRouter for this model.",
            )
        )
    if ratios:
        inputs.append(
            _enum_input(
                "aspect_ratio",
                ratios,
                display_name="aspect ratio",
                default=_preferred(ratios, "16:9", "9:16", "1:1"),
                tooltip="For H3 frame-to-video, OpenRouter derives this from the first frame.",
            )
        )
    if model.get("generate_audio") is not False:
        inputs.append(
            _enum_input(
                "generate_audio",
                ["false", "true", DEFAULT_SENTINEL],
                default="false",
                display_name="generate audio",
                tooltip="False is the cost-conscious default; provider default omits the field.",
            )
        )
    if model.get("seed") is True:
        inputs.append(
            IO.Int.Input(
                "seed",
                default=-1,
                min=-1,
                max=2_147_483_647,
                step=1,
                advanced=True,
                tooltip="Deterministic seed; -1 omits it.",
            )
        )
    if "first_frame" in frames:
        inputs.append(
            IO.Image.Input(
                "first_frame",
                optional=True,
                tooltip="Optional first frame. Connect one IMAGE, not a batch.",
            )
        )
    if "last_frame" in frames:
        inputs.append(
            IO.Image.Input(
                "last_frame",
                optional=True,
                tooltip="Optional last frame. Requires a first frame for strict validation.",
            )
        )
    if "image" in modalities:
        inputs.append(
            IO.Autogrow.Input(
                "reference_images",
                template=IO.Autogrow.TemplateNames(
                    IO.Image.Input("image"),
                    names=[f"reference_image_{index}" for index in range(1, MAX_VIDEO_REFERENCE_IMAGES + 1)],
                    min=0,
                ),
                tooltip=(
                    "Multimodal guide images. In strict mode, do not combine these with first/last frame inputs."
                ),
            )
        )
    if "video" in modalities:
        inputs.append(
            IO.Autogrow.Input(
                "reference_videos",
                template=IO.Autogrow.TemplateNames(
                    IO.Video.Input("video"),
                    names=[f"reference_video_{index}" for index in range(1, MAX_VIDEO_REFERENCE_VIDEOS + 1)],
                    min=0,
                ),
                tooltip="Catalogue-advertised multimodal video references, encoded as H.264 MP4.",
            )
        )
    if "audio" in modalities:
        inputs.append(
            IO.Autogrow.Input(
                "reference_audio",
                template=IO.Autogrow.TemplateNames(
                    IO.Audio.Input("audio"),
                    names=[f"reference_audio_{index}" for index in range(1, MAX_VIDEO_REFERENCE_AUDIO + 1)],
                    min=0,
                ),
                tooltip="Catalogue-advertised audio references, encoded as WAV.",
            )
        )
    inputs.append(
        IO.String.Input(
            "remote_references_json",
            default="",
            multiline=True,
            advanced=True,
            placeholder='[{"type":"image_url","image_url":{"url":"https://…"}}]',
            tooltip="Optional OpenRouter input_references[] objects using HTTPS URLs.",
        )
    )
    inputs.extend(_provider_inputs(model, media_type="video"))
    return inputs


def _effective_image_metadata(model: dict[str, Any], route: str | None) -> dict[str, Any]:
    if not route:
        return model
    details = model.get("endpoint_details") or {}
    endpoints = details.get("endpoints") or (details.get("data") or {}).get("endpoints") or []
    for endpoint in endpoints:
        if not isinstance(endpoint, dict):
            continue
        tag = endpoint.get("provider_tag") or endpoint.get("tag")
        if str(tag) != route:
            continue
        effective = deepcopy(model)
        if isinstance(endpoint.get("supported_parameters"), dict):
            effective["supported_parameters"] = deepcopy(endpoint["supported_parameters"])
        effective["allowed_passthrough_parameters"] = list(
            endpoint.get("allowed_passthrough_parameters") or []
        )
        # Once a route is pinned, validate against that endpoint rather than the
        # union of parameters advertised by every endpoint for the model.
        effective["endpoint_details"] = {"endpoints": [deepcopy(endpoint)]}
        return effective
    return model


async def _provider_payload(
    *,
    media_type: str,
    model: dict[str, Any],
    model_config: dict[str, Any],
    strict: bool,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    route_value = str(model_config.get("provider_route") or "")
    route = None if route_value in {"", AUTOMATIC_PROVIDER} else route_value
    effective = _effective_image_metadata(model, route) if media_type == "image" else model
    allowed = passthrough_parameters(effective)
    friendly = parse_special_values(model_config, allowed)
    raw = parse_provider_json(str(model_config.get("provider_options_json") or ""))

    options_slug = provider_slug_for_route(model, route)
    if (friendly or raw) and not options_slug:
        options_slug = await OpenRouterClient(require_key=False, timeout=30).provider_slug(
            str(model.get("id")), media_type=media_type
        )
    provider = build_provider_payload(
        media_type=media_type,
        provider_tag=options_slug or "",
        allowed=allowed,
        friendly_values=friendly,
        raw_json=raw,
        strict=strict,
    )

    if media_type == "image":
        route_fields: dict[str, Any] = {}
        if route:
            route_fields["only"] = [route]
        fallbacks = model_config.get("allow_fallbacks", DEFAULT_SENTINEL)
        if fallbacks != DEFAULT_SENTINEL:
            route_fields["allow_fallbacks"] = str(fallbacks).lower() == "true"
        provider_sort = model_config.get("provider_sort", DEFAULT_SENTINEL)
        if provider_sort != DEFAULT_SENTINEL:
            route_fields["sort"] = provider_sort
        if route_fields:
            provider = {**route_fields, **(provider or {})}
    return provider, effective


def _autogrow_values(config: dict[str, Any], key: str) -> list[Any]:
    value = config.get(key) or {}
    if not isinstance(value, dict):
        return []
    return [item for item in value.values() if item is not None]


def _one_frame_data_url(value: torch.Tensor, *, max_megapixels: float) -> str:
    if value.ndim == 4 and value.shape[0] != 1:
        raise ValueError("A first/last frame input must contain exactly one image, not a batch")
    urls = image_tensors_to_data_urls([value], max_megapixels=max_megapixels)
    if len(urls) != 1:
        raise ValueError("Could not encode the first/last frame")
    return urls[0]


def _parse_remote_references(raw: str) -> list[dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return []
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"remote_references_json is invalid JSON: {exc}") from exc
    if not isinstance(value, list):
        raise ValueError("remote_references_json must be a JSON array")
    result: list[dict[str, Any]] = []
    mapping = {
        "image_url": "image_url",
        "video_url": "video_url",
        "audio_url": "audio_url",
    }
    for index, item in enumerate(value):
        if not isinstance(item, dict) or item.get("type") not in mapping:
            raise ValueError(f"Remote reference {index} has an invalid or missing type")
        part = item.get(mapping[str(item["type"])])
        url = part.get("url") if isinstance(part, dict) else None
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ValueError(f"Remote reference {index} must contain an HTTPS URL")
        result.append(deepcopy(item))
    return result


def _actual_cost(response: dict[str, Any]) -> float | None:
    usage = response.get("usage")
    if not isinstance(usage, dict) or usage.get("cost") is None:
        return None
    try:
        return float(usage["cost"])
    except (TypeError, ValueError):
        return None


def _image_response_summary(response: dict[str, Any]) -> dict[str, Any]:
    summary = deepcopy(response)
    data = summary.get("data")
    if isinstance(data, list):
        summary["data"] = [
            {
                key: value
                for key, value in item.items()
                if key != "b64_json"
            }
            if isinstance(item, dict)
            else {"invalid_item": True}
            for item in data
        ]
    return summary


def _interrupt_check() -> None:
    import comfy.model_management

    comfy.model_management.throw_exception_if_processing_interrupted()


async def _poll_video(
    *,
    client: OpenRouterClient,
    provider_job_id: str,
    local_job_id: str,
    poll_interval: float,
    timeout_seconds: float,
    progress: Any,
) -> dict[str, Any]:
    started = time.monotonic()
    while True:
        status_response = await await_interruptibly(
            client.video_status(provider_job_id),
            interrupt_check=_interrupt_check,
            interval=0.5,
        )
        status = str(status_response.get("status") or "unknown").lower()
        update_job(local_job_id, status=status, actual_cost=_actual_cost(status_response))
        elapsed = time.monotonic() - started
        progress.update_absolute(min(88, 8 + int(80 * elapsed / max(timeout_seconds, 1))))
        if status in TERMINAL_VIDEO_STATUSES:
            return status_response
        if elapsed >= timeout_seconds:
            update_job(
                local_job_id,
                status="polling_timeout",
                error="Local polling timed out; the remote OpenRouter task may still continue and be billed.",
            )
            raise TimeoutError(
                f"Stopped local polling after {timeout_seconds:g}s. Remote job {provider_job_id} may "
                f"still continue and be billed; resume it with OpenRouter Studio · Resume Video."
            )
        await await_interruptibly(
            asyncio.sleep(poll_interval),
            interrupt_check=_interrupt_check,
            interval=min(0.5, poll_interval),
        )


async def _download_video_result(
    *,
    client: OpenRouterClient,
    status_response: dict[str, Any],
    provider_job_id: str,
    local_job_id: str,
    model_id: str,
    progress: Any,
) -> tuple[Any, torch.Tensor, Path, str, float | None]:
    status = str(status_response.get("status") or "unknown").lower()
    if status != "completed":
        message = str(status_response.get("error") or f"Video job ended with status {status}")
        update_job(local_job_id, status=status, error=message, actual_cost=_actual_cost(status_response))
        raise RuntimeError(f"OpenRouter video job {provider_job_id} {status}: {message}")

    destination = output_directory() / f"{unique_output_stem(model_id, provider_job_id)}.mp4"

    def on_download(written: int, total: int | None) -> None:
        if total:
            progress.update_absolute(min(99, 90 + int(9 * written / total)))
        _interrupt_check()

    path, content_type = await await_interruptibly(
        client.download_video(provider_job_id, destination, progress=on_download),
        interrupt_check=_interrupt_check,
        interval=0.5,
    )
    warning = ""
    try:
        poster = video_poster(path)
    except Exception as exc:
        poster = torch.zeros((1, 64, 64, 3), dtype=torch.float32)
        warning = f"Poster preview could not be decoded: {exc}"
    actual = _actual_cost(status_response)
    update_job(
        local_job_id,
        status="completed",
        output_path=str(path),
        actual_cost=actual,
        error=warning or None,
    )
    progress.update_absolute(100)
    return InputImpl.VideoFromFile(str(path)), poster, path, content_type, actual


class OpenRouterStudioImage(IO.ComfyNode):
    @classmethod
    def define_schema(cls) -> IO.Schema:
        options = [
            IO.DynamicCombo.Option(str(model["id"]), _image_model_inputs(model))
            for model in _sorted_models("image")
            if model.get("id")
        ]
        return IO.Schema(
            node_id="OpenRouterStudioImage",
            display_name="OpenRouter Studio · Image",
            category=CATEGORY_IMAGE,
            essentials_category="Image Generation",
            description=(
                "Generate or edit images through OpenRouter using your own key. Model-specific "
                "controls come from the live catalogue; vector SVG results are preserved and previewed."
            ),
            search_aliases=["OpenRouter image", "BYOK image", "GPT Image", "Nano Banana", "Recraft"],
            inputs=[
                IO.DynamicCombo.Input(
                    "model",
                    options=options,
                    tooltip="Every image model in the current OpenRouter image catalogue.",
                ),
                IO.Boolean.Input(
                    "strict_validation",
                    default=True,
                    tooltip="Reject controls not advertised for the selected model or endpoint before submission.",
                ),
                IO.Boolean.Input(
                    "save_raw_artifacts",
                    default=True,
                    tooltip="Save returned PNG/JPEG/WebP/SVG bytes in ComfyUI/output/openrouter_studio.",
                    advanced=True,
                ),
                IO.Float.Input(
                    "reference_max_megapixels",
                    default=16.0,
                    min=1.0,
                    max=80.0,
                    step=1.0,
                    tooltip="Oversized local references are downscaled before upload.",
                    advanced=True,
                ),
                IO.Int.Input(
                    "request_timeout_seconds",
                    default=600,
                    min=30,
                    max=3600,
                    step=30,
                    advanced=True,
                ),
                IO.String.Input(
                    "studio_reference_manifest",
                    default="",
                    multiline=False,
                    advanced=True,
                    tooltip=(
                        "Local-only Reference Inspector metadata. OpenRouter Studio manages this "
                        "automatically; it is never sent to OpenRouter."
                    ),
                ),
                IO.Int.Input(
                    "rerun_nonce",
                    default=0,
                    min=0,
                    max=2_147_483_647,
                    step=1,
                    control_after_generate=True,
                    tooltip="Increment intentionally to request a fresh result with otherwise identical inputs.",
                    advanced=True,
                ),
            ],
            outputs=[
                IO.Image.Output(display_name="images"),
                IO.Mask.Output(display_name="masks"),
                IO.String.Output(display_name="local job id"),
                IO.String.Output(display_name="metadata JSON"),
                IO.String.Output(display_name="artifact paths JSON"),
                IO.Float.Output(display_name="actual cost USD"),
            ],
        )

    @classmethod
    async def execute(
        cls,
        model: dict[str, Any],
        strict_validation: bool,
        save_raw_artifacts: bool,
        reference_max_megapixels: float,
        request_timeout_seconds: int,
        studio_reference_manifest: str,
        rerun_nonce: int,
    ) -> IO.NodeOutput:
        del rerun_nonce
        model_id = str(model.get("model") or "")
        metadata = model_by_id("image", model_id)
        if metadata is None:
            raise ValueError(f"Image model {model_id!r} is not in the current OpenRouter catalogue")
        if metadata.get("deprecated"):
            raise ValueError(f"{model_id} has left the live catalogue and is retained only for workflow compatibility")

        reference_tensors = _autogrow_values(model, "reference_images")
        reference_urls = image_tensors_to_data_urls(
            reference_tensors,
            max_megapixels=float(reference_max_megapixels),
        )
        provider, effective = await _provider_payload(
            media_type="image",
            model=metadata,
            model_config=model,
            strict=bool(strict_validation),
        )
        payload_config = dict(model)
        if int(payload_config.get("seed", -1)) < 0:
            payload_config.pop("seed", None)
        payload = build_image_payload(
            model_metadata=effective,
            model_config=payload_config,
            reference_urls=reference_urls,
            provider=provider,
            strict=bool(strict_validation),
        )
        local_job_id = create_job(
            media_type="image",
            model_id=model_id,
            prompt=str(model.get("prompt") or ""),
            request_summary=_local_request_summary(payload, studio_reference_manifest),
            request_fingerprint=payload,
        )
        client = OpenRouterClient(timeout=float(request_timeout_seconds))
        update_job(local_job_id, status="submitting")
        try:
            response = await await_interruptibly(
                client.generate_image(payload),
                interrupt_check=_interrupt_check,
                interval=0.5,
            )
        except OpenRouterAPIError as exc:
            ambiguous = exc.status is None
            update_job(
                local_job_id,
                status="submission_unknown" if ambiguous else "failed",
                error=str(exc),
            )
            suffix = (
                " The request had no definitive response and was not retried; check OpenRouter activity before resubmitting."
                if ambiguous
                else ""
            )
            raise RuntimeError(f"OpenRouter image request failed: {exc}.{suffix}") from exc
        except BaseException as exc:
            try:
                from comfy.model_management import InterruptProcessingException
            except ImportError:
                InterruptProcessingException = ()  # type: ignore[assignment,misc]
            if isinstance(exc, InterruptProcessingException):
                update_job(
                    local_job_id,
                    status="submission_unknown",
                    error=(
                        "The local image request was interrupted before a definitive response. "
                        "The POST was not retried; inspect OpenRouter activity before resubmitting."
                    ),
                )
            raise

        actual = _actual_cost(response)
        try:
            images, masks, paths, image_details = decode_image_response(
                response,
                model_id=model_id,
                save_raw=bool(save_raw_artifacts),
            )
        except Exception as exc:
            update_job(
                local_job_id,
                status="completed_decode_failed",
                actual_cost=actual,
                error=str(exc),
            )
            raise
        update_job(
            local_job_id,
            status="completed",
            output_path=paths[0] if paths else None,
            actual_cost=actual,
        )
        metadata_out = {
            "local_job_id": local_job_id,
            "model": model_id,
            "request": redact_payload(payload),
            "response": _image_response_summary(response),
            "images": image_details,
            "actual_cost_usd": actual,
        }
        return IO.NodeOutput(
            images,
            masks,
            local_job_id,
            compact_metadata(metadata_out),
            artifacts_json(paths),
            actual if actual is not None else -1.0,
        )


class OpenRouterStudioVideo(IO.ComfyNode):
    @classmethod
    def define_schema(cls) -> IO.Schema:
        options = [
            IO.DynamicCombo.Option(str(model["id"]), _video_model_inputs(model))
            for model in _sorted_models("video")
            if model.get("id")
        ]
        return IO.Schema(
            node_id="OpenRouterStudioVideo",
            display_name="OpenRouter Studio · Video",
            category=CATEGORY_VIDEO,
            essentials_category="Video Generation",
            description=(
                "Generate OpenRouter video with first/last frames, multimodal references, native audio, "
                "provider options, transparent cost estimates, and an interruption-safe local job ledger."
            ),
            search_aliases=["OpenRouter video", "H3", "Hailuo 3", "Seedance 2", "Seedance Fast", "BYOK video"],
            inputs=[
                IO.DynamicCombo.Input(
                    "model",
                    options=options,
                    tooltip="Every video model in the current OpenRouter video catalogue.",
                ),
                IO.Boolean.Input(
                    "strict_validation",
                    default=True,
                    tooltip="Validate catalogue capabilities and provider allowlists before submission.",
                ),
                IO.Float.Input(
                    "reference_max_megapixels",
                    default=12.0,
                    min=1.0,
                    max=80.0,
                    step=1.0,
                    advanced=True,
                ),
                IO.String.Input(
                    "callback_url",
                    default="",
                    placeholder="https://… (optional)",
                    tooltip="Optional HTTPS OpenRouter completion webhook.",
                    advanced=True,
                ),
                IO.Float.Input(
                    "poll_interval_seconds",
                    default=5.0,
                    min=1.0,
                    max=60.0,
                    step=0.5,
                    advanced=True,
                ),
                IO.Int.Input(
                    "poll_timeout_seconds",
                    default=3600,
                    min=60,
                    max=86_400,
                    step=60,
                    advanced=True,
                    tooltip="Stopping local polling does not cancel the remote job.",
                ),
                IO.String.Input(
                    "studio_reference_manifest",
                    default="",
                    multiline=False,
                    advanced=True,
                    tooltip=(
                        "Local-only Reference Inspector metadata. OpenRouter Studio manages this "
                        "automatically; it is never sent to OpenRouter."
                    ),
                ),
                IO.Int.Input(
                    "rerun_nonce",
                    default=0,
                    min=0,
                    max=2_147_483_647,
                    step=1,
                    control_after_generate=True,
                    advanced=True,
                    tooltip="Increment intentionally to submit a fresh job with otherwise identical inputs.",
                ),
            ],
            outputs=[
                IO.Video.Output(display_name="video"),
                IO.Image.Output(display_name="poster"),
                IO.String.Output(display_name="local job id"),
                IO.String.Output(display_name="provider job id"),
                IO.String.Output(display_name="metadata JSON"),
                IO.Float.Output(display_name="estimated cost USD"),
                IO.Float.Output(display_name="actual cost USD"),
            ],
        )

    @classmethod
    async def execute(
        cls,
        model: dict[str, Any],
        strict_validation: bool,
        reference_max_megapixels: float,
        callback_url: str,
        poll_interval_seconds: float,
        poll_timeout_seconds: int,
        studio_reference_manifest: str,
        rerun_nonce: int,
    ) -> IO.NodeOutput:
        del rerun_nonce
        model_id = str(model.get("model") or "")
        metadata = model_by_id("video", model_id)
        if metadata is None:
            raise ValueError(f"Video model {model_id!r} is not in the current OpenRouter catalogue")
        if metadata.get("deprecated"):
            raise ValueError(f"{model_id} has left the live catalogue and is retained only for compatibility")

        prompt = str(model.get("prompt") or "")
        prompt_limit = 10_000
        if model_id == "minimax/hailuo-3":
            prompt_limit = 7_000
        elif model_id == "minimax/hailuo-2.3":
            prompt_limit = 2_000
        elif model_id == "alibaba/wan-2.7":
            prompt_limit = 5_000
        if len(prompt) > prompt_limit:
            raise ValueError(f"{model_id} prompt exceeds the {prompt_limit:,}-character limit")

        frame_images: list[dict[str, Any]] = []
        for key, frame_type in (("first_frame", "first_frame"), ("last_frame", "last_frame")):
            value = model.get(key)
            if value is not None:
                frame_images.append(
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": _one_frame_data_url(
                                value,
                                max_megapixels=float(reference_max_megapixels),
                            )
                        },
                        "frame_type": frame_type,
                    }
                )
        if strict_validation and any(item["frame_type"] == "last_frame" for item in frame_images) and not any(
            item["frame_type"] == "first_frame" for item in frame_images
        ):
            raise ValueError("last_frame requires first_frame in strict mode")

        reference_images = _autogrow_values(model, "reference_images")
        reference_videos = _autogrow_values(model, "reference_videos")
        reference_audio = _autogrow_values(model, "reference_audio")
        references: list[dict[str, Any]] = [
            {"type": "image_url", "image_url": {"url": url}}
            for url in image_tensors_to_data_urls(
                reference_images,
                max_megapixels=float(reference_max_megapixels),
            )
        ]
        references.extend(
            {"type": "video_url", "video_url": {"url": video_to_mp4_data_url(video)}}
            for video in reference_videos
        )
        references.extend(
            {"type": "audio_url", "audio_url": {"url": audio_to_wav_data_url(audio)}}
            for audio in reference_audio
        )
        references.extend(_parse_remote_references(str(model.get("remote_references_json") or "")))

        image_ref_count = sum(1 for item in references if item.get("type") == "image_url")
        video_ref_count = sum(1 for item in references if item.get("type") == "video_url")
        audio_ref_count = sum(1 for item in references if item.get("type") == "audio_url")
        if strict_validation:
            modalities = set((metadata.get("architecture") or {}).get("input_modalities") or [])
            requested_modalities = ({"image"} if image_ref_count else set())
            requested_modalities |= {"video"} if video_ref_count else set()
            requested_modalities |= {"audio"} if audio_ref_count else set()
            unsupported = sorted(requested_modalities - modalities)
            if unsupported:
                raise ValueError(
                    f"{model_id} does not advertise these reference modalities: {', '.join(unsupported)}"
                )
        if image_ref_count > MAX_VIDEO_REFERENCE_IMAGES:
            raise ValueError(f"At most {MAX_VIDEO_REFERENCE_IMAGES} video guide images are accepted")
        if video_ref_count > MAX_VIDEO_REFERENCE_VIDEOS:
            raise ValueError(f"At most {MAX_VIDEO_REFERENCE_VIDEOS} video references are accepted")
        if audio_ref_count > MAX_VIDEO_REFERENCE_AUDIO:
            raise ValueError(f"At most {MAX_VIDEO_REFERENCE_AUDIO} audio references are accepted")
        if strict_validation and audio_ref_count and not (image_ref_count or video_ref_count or frame_images):
            raise ValueError("Audio-only reference mode is not supported; add a visual reference")
        if strict_validation and frame_images and references:
            raise ValueError(
                "Do not combine frame_images with input_references in strict mode; providers may ignore one mode."
            )

        provider, _ = await _provider_payload(
            media_type="video",
            model=metadata,
            model_config=model,
            strict=bool(strict_validation),
        )
        payload_config = dict(model)
        if int(payload_config.get("seed", -1)) < 0:
            payload_config.pop("seed", None)
        if payload_config.get("duration") == 0:
            payload_config.pop("duration", None)
        payload = build_video_payload(
            model_metadata=metadata,
            model_config=payload_config,
            frame_images=frame_images,
            input_references=references,
            provider=provider,
            callback_url=callback_url,
            strict=bool(strict_validation),
        )
        estimated = estimate_video_cost(
            metadata,
            payload_config,
            reference_image_count=image_ref_count + len(frame_images),
            has_frame=bool(frame_images),
        )
        local_job_id = create_job(
            media_type="video",
            model_id=model_id,
            prompt=prompt,
            request_summary=_local_request_summary(payload, studio_reference_manifest),
            request_fingerprint=payload,
            estimated_cost=estimated,
        )
        client = OpenRouterClient(timeout=max(120.0, float(poll_interval_seconds) * 4))
        progress = __import__("comfy.utils", fromlist=["ProgressBar"]).ProgressBar(100)
        progress.update_absolute(1)
        update_job(local_job_id, status="submitting")
        provider_job_id = ""
        try:
            submission = await await_interruptibly(
                client.submit_video(payload),
                interrupt_check=_interrupt_check,
                interval=0.5,
            )
            provider_job_id = str(submission.get("id") or "")
            if not provider_job_id:
                update_job(local_job_id, status="failed", error="Submission response did not include id")
                raise RuntimeError("OpenRouter accepted no usable video job ID")
            update_job(
                local_job_id,
                provider_job_id=provider_job_id,
                status=str(submission.get("status") or "pending"),
                actual_cost=_actual_cost(submission),
            )
            progress.update_absolute(8)
            status_response = submission
            if str(submission.get("status") or "pending").lower() not in TERMINAL_VIDEO_STATUSES:
                status_response = await _poll_video(
                    client=client,
                    provider_job_id=provider_job_id,
                    local_job_id=local_job_id,
                    poll_interval=float(poll_interval_seconds),
                    timeout_seconds=float(poll_timeout_seconds),
                    progress=progress,
                )
            video, poster, path, content_type, actual = await _download_video_result(
                client=client,
                status_response=status_response,
                provider_job_id=provider_job_id,
                local_job_id=local_job_id,
                model_id=model_id,
                progress=progress,
            )
        except OpenRouterAPIError as exc:
            if provider_job_id:
                update_job(
                    local_job_id,
                    status="local_io_failed",
                    error=(
                        f"{exc}. Remote job may continue; resume with provider ID {provider_job_id}."
                    ),
                )
                raise RuntimeError(
                    f"Local polling/download failed for remote job {provider_job_id}: {exc}. "
                    "The remote task may continue and be billed; use Resume Video."
                ) from exc
            update_job(local_job_id, status="submission_unknown" if exc.status is None else "failed", error=str(exc))
            suffix = (
                " Its state is unknown and the POST was not retried; inspect OpenRouter activity before resubmitting."
                if exc.status is None
                else ""
            )
            raise RuntimeError(f"OpenRouter video submission failed: {exc}.{suffix}") from exc
        except BaseException as exc:
            try:
                from comfy.model_management import InterruptProcessingException
            except ImportError:
                InterruptProcessingException = ()  # type: ignore[assignment,misc]
            if isinstance(exc, InterruptProcessingException):
                message = (
                    "Local polling was interrupted. The remote OpenRouter job may continue and be billed. "
                    f"Resume provider job {provider_job_id}."
                    if provider_job_id
                    else "Video submission was interrupted before a provider job ID was received; check OpenRouter activity."
                )
                update_job(
                    local_job_id,
                    status="polling_interrupted" if provider_job_id else "submission_unknown",
                    error=message,
                )
            raise

        result_metadata = {
            "local_job_id": local_job_id,
            "provider_job_id": provider_job_id,
            "model": model_id,
            "status": status_response,
            "content_type": content_type,
            "output_path": str(path),
            "estimated_cost_usd": estimated,
            "actual_cost_usd": actual,
            "request": redact_payload(payload),
            "remote_cancel_supported": False,
        }
        return IO.NodeOutput(
            video,
            poster,
            local_job_id,
            provider_job_id,
            compact_metadata(result_metadata),
            estimated if estimated is not None else -1.0,
            actual if actual is not None else -1.0,
        )


class OpenRouterStudioResumeVideo(IO.ComfyNode):
    @classmethod
    def define_schema(cls) -> IO.Schema:
        return IO.Schema(
            node_id="OpenRouterStudioResumeVideo",
            display_name="OpenRouter Studio · Resume Video",
            category=CATEGORY_VIDEO,
            description=(
                "Resume polling or re-download an existing OpenRouter video by local ledger ID or provider job ID. "
                "This node never submits a new generation request."
            ),
            search_aliases=["resume OpenRouter", "fetch video job", "recover video"],
            inputs=[
                IO.String.Input(
                    "job_id",
                    default="",
                    placeholder="local UUID or OpenRouter job-…",
                    tooltip="Accepts a local Studio job ID or the OpenRouter provider job ID.",
                ),
                IO.Float.Input(
                    "poll_interval_seconds",
                    default=5.0,
                    min=1.0,
                    max=60.0,
                    step=0.5,
                    advanced=True,
                ),
                IO.Int.Input(
                    "poll_timeout_seconds",
                    default=3600,
                    min=60,
                    max=86_400,
                    step=60,
                    advanced=True,
                ),
                IO.Boolean.Input(
                    "prefer_local_completed_file",
                    default=True,
                    tooltip="Reuse a completed local artifact when it still exists; otherwise fetch from OpenRouter.",
                ),
            ],
            outputs=[
                IO.Video.Output(display_name="video"),
                IO.Image.Output(display_name="poster"),
                IO.String.Output(display_name="local job id"),
                IO.String.Output(display_name="provider job id"),
                IO.String.Output(display_name="metadata JSON"),
                IO.Float.Output(display_name="actual cost USD"),
            ],
        )

    @classmethod
    async def execute(
        cls,
        job_id: str,
        poll_interval_seconds: float,
        poll_timeout_seconds: int,
        prefer_local_completed_file: bool,
    ) -> IO.NodeOutput:
        identifier = job_id.strip()
        if not identifier:
            raise ValueError("Enter a local or OpenRouter video job ID")
        ledger_job = get_job(identifier)
        if ledger_job and ledger_job.get("media_type") != "video":
            raise ValueError(f"{identifier} belongs to an image job, not a video job")

        if ledger_job:
            local_job_id = str(ledger_job["local_job_id"])
            provider_job_id = str(ledger_job.get("provider_job_id") or "")
            model_id = str(ledger_job.get("model_id") or "unknown-video")
            local_path = Path(str(ledger_job.get("output_path") or ""))
            if prefer_local_completed_file and local_path.is_file():
                video = InputImpl.VideoFromFile(str(local_path))
                try:
                    poster = video_poster(local_path)
                except Exception:
                    poster = torch.zeros((1, 64, 64, 3), dtype=torch.float32)
                metadata = {
                    "source": "local ledger artifact",
                    "local_job_id": local_job_id,
                    "provider_job_id": provider_job_id,
                    "output_path": str(local_path),
                    "status": ledger_job.get("status"),
                    "actual_cost_usd": ledger_job.get("actual_cost"),
                }
                actual = ledger_job.get("actual_cost")
                return IO.NodeOutput(
                    video,
                    poster,
                    local_job_id,
                    provider_job_id,
                    compact_metadata(metadata),
                    float(actual) if actual is not None else -1.0,
                )
            if not provider_job_id:
                raise ValueError(
                    f"Local job {local_job_id} has no provider ID. Its status is {ledger_job.get('status')}; "
                    "inspect OpenRouter activity before resubmitting."
                )
        else:
            provider_job_id = identifier
            model_id = "resumed-video"
            local_job_id = create_job(
                media_type="video",
                model_id=model_id,
                prompt="",
                request_summary={"resume_provider_job_id": provider_job_id},
                request_fingerprint={"resume_provider_job_id": provider_job_id},
            )
            update_job(local_job_id, provider_job_id=provider_job_id, status="resuming")

        client = OpenRouterClient(timeout=max(120.0, float(poll_interval_seconds) * 4))
        progress = __import__("comfy.utils", fromlist=["ProgressBar"]).ProgressBar(100)
        progress.update_absolute(3)
        try:
            status_response = await _poll_video(
                client=client,
                provider_job_id=provider_job_id,
                local_job_id=local_job_id,
                poll_interval=float(poll_interval_seconds),
                timeout_seconds=float(poll_timeout_seconds),
                progress=progress,
            )
            video, poster, path, content_type, actual = await _download_video_result(
                client=client,
                status_response=status_response,
                provider_job_id=provider_job_id,
                local_job_id=local_job_id,
                model_id=model_id,
                progress=progress,
            )
        except BaseException as exc:
            try:
                from comfy.model_management import InterruptProcessingException
            except ImportError:
                InterruptProcessingException = ()  # type: ignore[assignment,misc]
            if isinstance(exc, InterruptProcessingException):
                update_job(
                    local_job_id,
                    status="polling_interrupted",
                    error=(
                        "Local polling was interrupted. The remote job may continue and be billed; "
                        f"resume provider job {provider_job_id}."
                    ),
                )
            raise
        metadata = {
            "source": "OpenRouter resume/fetch",
            "local_job_id": local_job_id,
            "provider_job_id": provider_job_id,
            "status": status_response,
            "content_type": content_type,
            "output_path": str(path),
            "actual_cost_usd": actual,
            "paid_generation_post_performed": False,
        }
        return IO.NodeOutput(
            video,
            poster,
            local_job_id,
            provider_job_id,
            compact_metadata(metadata),
            actual if actual is not None else -1.0,
        )


class OpenRouterStudioStatus(IO.ComfyNode):
    @classmethod
    def define_schema(cls) -> IO.Schema:
        return IO.Schema(
            node_id="OpenRouterStudioStatus",
            display_name="OpenRouter Studio · Status",
            category=CATEGORY_SYSTEM,
            description="Inspect secure key state, catalogue provenance/counts, and optional OpenRouter credit data.",
            search_aliases=["OpenRouter account", "OpenRouter catalogue", "OpenRouter credits"],
            inputs=[
                IO.Boolean.Input(
                    "check_credits",
                    default=False,
                    tooltip="Performs a read-only authenticated credits GET; never submits generation.",
                )
            ],
            outputs=[
                IO.Boolean.Output(display_name="key configured"),
                IO.String.Output(display_name="key source"),
                IO.String.Output(display_name="catalogue JSON"),
                IO.String.Output(display_name="credits JSON"),
            ],
        )

    @classmethod
    async def execute(cls, check_credits: bool) -> IO.NodeOutput:
        status = key_status()
        catalogue = get_catalog()
        catalogue_summary = {
            "source": catalogue.get("source"),
            "fetched_at": catalogue.get("fetched_at"),
            "schema_version": catalogue.get("schema_version"),
            "image_models": len(catalogue.get("images") or []),
            "video_models": len(catalogue.get("videos") or []),
        }
        credits: dict[str, Any] = {"checked": False}
        if check_credits:
            if not status.get("configured"):
                credits = {"checked": False, "error": "OpenRouter key is not configured"}
            else:
                try:
                    credits = {"checked": True, "response": await OpenRouterClient(timeout=30).credits()}
                except Exception as exc:
                    credits = {"checked": True, "error": str(exc)}
        return IO.NodeOutput(
            bool(status.get("configured")),
            str(status.get("source") or "not configured"),
            compact_metadata(catalogue_summary),
            compact_metadata(credits),
        )


class OpenRouterStudioAsset(IO.ComfyNode):
    """Load a non-destructive Studio editor asset into the Comfy graph."""

    @classmethod
    def define_schema(cls) -> IO.Schema:
        return IO.Schema(
            node_id="OpenRouterStudioAsset",
            display_name="OpenRouter Studio · Asset",
            category=CATEGORY_ASSETS,
            description=(
                "Load an image and optional painted mask saved by Studio Mode. "
                "The asset identifier is local to this ComfyUI installation."
            ),
            search_aliases=[
                "OpenRouter asset",
                "Studio image",
                "Studio mask",
                "edited image",
            ],
            inputs=[
                IO.String.Input(
                    "asset_id",
                    default="",
                    placeholder="Studio asset UUID",
                    tooltip=(
                        "Created automatically by the Job & Asset Center or Image "
                        "Editing Workspace. It contains no API key or prompt."
                    ),
                ),
                IO.Boolean.Input(
                    "use_saved_mask",
                    default=True,
                    tooltip=(
                        "Use the mask painted in Studio when present. Otherwise the "
                        "MASK output is derived from image transparency."
                    ),
                ),
            ],
            outputs=[
                IO.Image.Output(display_name="image"),
                IO.Mask.Output(display_name="mask"),
                IO.String.Output(display_name="asset name"),
                IO.String.Output(display_name="asset metadata JSON"),
            ],
        )

    @classmethod
    async def execute(cls, asset_id: str, use_saved_mask: bool) -> IO.NodeOutput:
        identifier = asset_id.strip()
        if not identifier:
            raise ValueError("Choose an asset in OpenRouter Studio or enter its asset ID")
        record = get_asset(identifier)
        if record is None:
            raise ValueError(
                f"Studio asset {identifier!r} was not found on this ComfyUI installation"
            )

        try:
            image = load_asset_image(identifier)
        except Exception as exc:
            raise ValueError(f"Studio asset {identifier!r} could not be decoded") from exc

        pixels = np.asarray(image, dtype=np.float32) / 255.0
        image_tensor = torch.from_numpy(pixels[..., :3].copy()).unsqueeze(0)
        mask_tensor = torch.from_numpy((1.0 - pixels[..., 3]).copy()).unsqueeze(0)

        if use_saved_mask:
            try:
                saved_mask = load_asset_mask(identifier)
                if saved_mask is not None:
                    # Ingest rejects size mismatches. Keep this guard explicit
                    # so manually corrupted stores fail instead of distorting a
                    # user's carefully painted mask.
                    if saved_mask.size != image.size:
                        raise ValueError("saved mask dimensions no longer match the image")
                    mask_values = np.asarray(saved_mask, dtype=np.float32) / 255.0
                    mask_tensor = torch.from_numpy(mask_values.copy()).unsqueeze(0)
            except Exception as exc:
                raise ValueError(
                    f"Studio asset {identifier!r} has an unreadable saved mask"
                ) from exc

        metadata = public_asset(record)
        return IO.NodeOutput(
            image_tensor,
            mask_tensor,
            str(metadata.get("name") or "Studio asset"),
            compact_metadata(metadata),
        )


NODE_LIST: list[type[IO.ComfyNode]] = [
    OpenRouterStudioImage,
    OpenRouterStudioVideo,
    OpenRouterStudioResumeVideo,
    OpenRouterStudioAsset,
    OpenRouterStudioStatus,
]
