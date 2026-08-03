from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from typing import Any

from .specs import DEFAULT_SENTINEL


NORMALIZED_IMAGE_FIELDS = (
    "resolution",
    "aspect_ratio",
    "quality",
    "output_format",
    "background",
)

_IMAGE_REFERENCE_MENTION = re.compile(r"(?<![\w@])@image_ref(\d+)\b", re.IGNORECASE)
_REFERENCE_ORDINALS = (
    "",
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "sixth",
    "seventh",
    "eighth",
    "ninth",
    "tenth",
    "eleventh",
    "twelfth",
    "thirteenth",
    "fourteenth",
    "fifteenth",
    "sixteenth",
)


def _unique_reference_urls(reference_urls: list[str]) -> list[str]:
    """Collapse exact duplicate inputs without changing first-seen reference order."""

    return list(dict.fromkeys(reference_urls))


def _image_prompt(prompt: Any, *, reference_count: int) -> str:
    """Validate image instructions and compile local reference shortcuts."""

    text = str(prompt or "").strip()
    if not text:
        if reference_count:
            raise ValueError(
                "Add an instruction in the image prompt field. Connected references are visual "
                "context, but OpenRouter still requires a text prompt. Example: 'Keep the subject "
                "from the first reference image and change the background to a snowy forest.'"
            )
        raise ValueError("Image prompt cannot be empty")

    def replace_mention(match: re.Match[str]) -> str:
        index = int(match.group(1))
        if index < 1 or index > reference_count:
            noun = "image" if reference_count == 1 else "images"
            verb = "is" if reference_count == 1 else "are"
            raise ValueError(
                f"Prompt mentions @image_ref{index}, but only {reference_count} unique reference "
                f"{noun} {verb} connected. Connect reference_{index} or change the mention; exact "
                "duplicate images are sent once."
            )
        if index < len(_REFERENCE_ORDINALS):
            return f"the {_REFERENCE_ORDINALS[index]} reference image"
        return f"reference image {index}"

    return _IMAGE_REFERENCE_MENTION.sub(replace_mention, text)


def _descriptor(model: dict[str, Any], name: str) -> dict[str, Any] | None:
    supported = model.get("supported_parameters", {})
    value = supported.get(name) if isinstance(supported, dict) else None
    return value if isinstance(value, dict) else None


def _validate_descriptor(name: str, value: Any, descriptor: dict[str, Any]) -> None:
    kind = descriptor.get("type")
    if kind == "enum":
        values = descriptor.get("values", [])
        if values and value not in values:
            raise ValueError(f"{name}={value!r} is not supported; choose one of {values}")
    elif kind == "range":
        minimum = descriptor.get("min")
        maximum = descriptor.get("max")
        if minimum is not None and value < minimum:
            raise ValueError(f"{name} must be at least {minimum}")
        if maximum is not None and value > maximum:
            raise ValueError(f"{name} must be at most {maximum}")


def _not_default(value: Any) -> bool:
    return value not in {None, "", DEFAULT_SENTINEL}


def build_image_payload(
    *,
    model_metadata: dict[str, Any],
    model_config: dict[str, Any],
    reference_urls: list[str],
    provider: dict[str, Any] | None,
    strict: bool,
) -> dict[str, Any]:
    model_id = str(model_config.get("model", "")).strip()
    if not model_id:
        raise ValueError("An OpenRouter image model is required")
    unique_reference_urls = _unique_reference_urls(reference_urls)
    prompt = _image_prompt(
        model_config.get("prompt", ""), reference_count=len(unique_reference_urls)
    )
    payload: dict[str, Any] = {"model": model_id, "prompt": prompt}

    # Explicit pixels are authoritative in OpenRouter's image API. Suppressing the two
    # derived controls here prevents an avoidable 400 when a workflow changes only size.
    exact_size = str(model_config.get("size") or "").strip()
    if exact_size:
        if not (
            exact_size in {"512", "1K", "2K", "4K"}
            or re.fullmatch(r"[1-9]\d{1,4}x[1-9]\d{1,4}", exact_size)
        ):
            raise ValueError("size must be 512, 1K, 2K, 4K, or WIDTHxHEIGHT")
        payload["size"] = exact_size

    for name in NORMALIZED_IMAGE_FIELDS:
        if exact_size and name in {"resolution", "aspect_ratio"}:
            continue
        value = model_config.get(name)
        if not _not_default(value):
            continue
        descriptor = _descriptor(model_metadata, name)
        if strict and descriptor is None:
            raise ValueError(f"{name} is not advertised by {model_id}")
        if descriptor:
            _validate_descriptor(name, value, descriptor)
        payload[name] = value

    n_value = int(model_config.get("n", 1))
    n_descriptor = _descriptor(model_metadata, "n")
    if n_descriptor:
        _validate_descriptor("n", n_value, n_descriptor)
    elif strict and n_value != 1:
        raise ValueError(f"{model_id} does not advertise multiple image outputs")
    payload["n"] = n_value

    compression = int(model_config.get("output_compression", -1))
    if compression >= 0:
        descriptor = _descriptor(model_metadata, "output_compression")
        if strict and descriptor is None:
            raise ValueError(f"output_compression is not advertised by {model_id}")
        if descriptor:
            _validate_descriptor("output_compression", compression, descriptor)
        payload["output_compression"] = compression

    if "seed" in model_config:
        seed_descriptor = _descriptor(model_metadata, "seed")
        if strict and seed_descriptor is None:
            raise ValueError(f"seed is not advertised by {model_id}")
        payload["seed"] = int(model_config["seed"])

    reference_descriptor = _descriptor(model_metadata, "input_references")
    if unique_reference_urls:
        if strict and reference_descriptor is None:
            raise ValueError(f"{model_id} does not advertise image references")
        if reference_descriptor:
            _validate_descriptor(
                "input_references", len(unique_reference_urls), reference_descriptor
            )
        payload["input_references"] = [
            {"type": "image_url", "image_url": {"url": url}}
            for url in unique_reference_urls
        ]

    if provider:
        payload["provider"] = provider
    return payload


def _validate_video_choice(
    model: dict[str, Any], field: str, value: Any, *, strict: bool
) -> None:
    supported = model.get(field)
    if supported is None:
        if strict:
            raise ValueError(f"{field} is not advertised by {model.get('id')}")
        return
    if isinstance(supported, list) and supported and value not in supported:
        raise ValueError(f"{field}={value!r} is not supported; choose one of {supported}")


def build_video_payload(
    *,
    model_metadata: dict[str, Any],
    model_config: dict[str, Any],
    frame_images: list[dict[str, Any]],
    input_references: list[dict[str, Any]],
    provider: dict[str, Any] | None,
    callback_url: str,
    strict: bool,
) -> dict[str, Any]:
    model_id = str(model_config.get("model", "")).strip()
    prompt = str(model_config.get("prompt", "")).strip()
    if not model_id:
        raise ValueError("An OpenRouter video model is required")
    if not prompt and not frame_images and not input_references:
        raise ValueError("Provide a prompt, a frame image, or a reference asset")
    payload: dict[str, Any] = {"model": model_id}
    if prompt:
        payload["prompt"] = prompt

    duration = model_config.get("duration")
    if _not_default(duration) and int(duration) > 0:
        duration = int(duration)
        _validate_video_choice(model_metadata, "supported_durations", duration, strict=strict)
        payload["duration"] = duration

    exact_size = model_config.get("size", DEFAULT_SENTINEL)
    if _not_default(exact_size):
        _validate_video_choice(model_metadata, "supported_sizes", exact_size, strict=strict)
        payload["size"] = exact_size
    else:
        resolution = model_config.get("resolution")
        if _not_default(resolution):
            _validate_video_choice(model_metadata, "supported_resolutions", resolution, strict=strict)
            payload["resolution"] = resolution
        ratio = model_config.get("aspect_ratio")
        if model_id == "minimax/hailuo-3" and frame_images:
            ratio = DEFAULT_SENTINEL
        if _not_default(ratio):
            _validate_video_choice(model_metadata, "supported_aspect_ratios", ratio, strict=strict)
            payload["aspect_ratio"] = ratio

    audio = model_config.get("generate_audio", DEFAULT_SENTINEL)
    if _not_default(audio):
        capability = model_metadata.get("generate_audio")
        if strict and capability is False:
            raise ValueError(f"{model_id} does not support generated audio")
        payload["generate_audio"] = audio is True or str(audio).lower() == "true"

    if "seed" in model_config:
        capability = model_metadata.get("seed")
        if strict and capability is not True:
            raise ValueError(f"{model_id} does not advertise deterministic seed support")
        payload["seed"] = int(model_config["seed"])

    supported_frames = model_metadata.get("supported_frame_images")
    for frame in frame_images:
        frame_type = frame.get("frame_type")
        if strict:
            if not isinstance(supported_frames, list) or frame_type not in supported_frames:
                raise ValueError(f"{model_id} does not advertise {frame_type}")
    if frame_images:
        payload["frame_images"] = frame_images
    if input_references:
        payload["input_references"] = input_references

    callback = callback_url.strip()
    if callback:
        if not callback.startswith("https://"):
            raise ValueError("callback_url must use HTTPS")
        payload["callback_url"] = callback
    if provider:
        payload["provider"] = provider
    return payload


def _resolution_ratio_to_size(
    model: dict[str, Any], resolution: str | None, aspect_ratio: str | None
) -> tuple[int, int] | None:
    if not resolution or not aspect_ratio:
        return None
    sizes = model.get("supported_sizes")
    if not isinstance(sizes, list):
        return None
    target_pixels = {
        "480p": 480,
        "720p": 720,
        "768p": 768,
        "1080p": 1080,
        "1K": 1024,
        "2K": 2048,
        "4K": 2160,
    }.get(resolution)
    try:
        ratio_w, ratio_h = (float(part) for part in aspect_ratio.split(":", 1))
    except (ValueError, AttributeError):
        return None
    candidates: list[tuple[float, tuple[int, int]]] = []
    for size in sizes:
        match = re.fullmatch(r"(\d+)x(\d+)", str(size))
        if not match:
            continue
        width, height = int(match.group(1)), int(match.group(2))
        ratio_error = abs((width / height) - (ratio_w / ratio_h))
        short_edge = min(width, height)
        resolution_error = abs(short_edge - target_pixels) if target_pixels else 0
        candidates.append((ratio_error * 10000 + resolution_error, (width, height)))
    return min(candidates, default=(0, None), key=lambda item: item[0])[1]


def selected_video_size(model: dict[str, Any], config: dict[str, Any]) -> tuple[int, int] | None:
    exact = config.get("size")
    if _not_default(exact):
        match = re.fullmatch(r"(\d+)x(\d+)", str(exact))
        return (int(match.group(1)), int(match.group(2))) if match else None
    return _resolution_ratio_to_size(
        model,
        str(config.get("resolution")) if config.get("resolution") else None,
        str(config.get("aspect_ratio")) if config.get("aspect_ratio") else None,
    )


def estimate_video_cost(
    model: dict[str, Any], config: dict[str, Any], *, reference_image_count: int = 0, has_frame: bool = False
) -> float | None:
    skus = model.get("pricing_skus")
    if not isinstance(skus, dict):
        return None
    try:
        duration = int(config.get("duration"))
    except (TypeError, ValueError):
        return None
    resolution = str(config.get("resolution", ""))
    audio_value = config.get("generate_audio", DEFAULT_SENTINEL)
    audio = audio_value is True or str(audio_value).lower() == "true"

    if "video_tokens" in skus:
        size = selected_video_size(model, config)
        if not size:
            return None
        rate_key = "video_tokens_without_audio" if not audio and skus.get("video_tokens_without_audio") else "video_tokens"
        rate = float(skus[rate_key])
        width, height = size
        tokens = width * height * duration * 24 / 1024
        return tokens * rate

    candidates: list[str] = []
    if audio:
        candidates.extend(
            [
                f"duration_seconds_with_audio_{resolution.lower()}",
                "duration_seconds_with_audio",
            ]
        )
    else:
        candidates.extend(
            [
                f"duration_seconds_without_audio_{resolution.lower()}",
                "duration_seconds_without_audio",
            ]
        )
    mode = "image_to_video" if has_frame else "text_to_video"
    candidates.extend(
        [
            f"{mode}_duration_seconds_{resolution.lower()}",
            f"duration_seconds_{resolution.lower()}",
            "duration_seconds",
        ]
    )
    for key in candidates:
        if key in skus:
            result = float(skus[key]) * duration
            if "reference_images" in skus:
                result += float(skus["reference_images"]) * reference_image_count
            return result

    cents_candidates = [
        f"cents_per_video_output_second_{resolution.lower()}",
        "cents_per_second_output",
    ]
    for key in cents_candidates:
        if key in skus:
            result = float(skus[key]) * duration / 100
            if model.get("id") == "runway/aleph-2" and "minimum_cents_per_generation" in skus:
                result = max(result, float(skus["minimum_cents_per_generation"]) / 100)
            if "cents_per_image_input" in skus:
                result += float(skus["cents_per_image_input"]) * reference_image_count / 100
            return result
    return None


def redact_payload(payload: dict[str, Any]) -> dict[str, Any]:
    def sanitize(value: Any, key: str = "") -> Any:
        if key == "prompt" and isinstance(value, str):
            return {"sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(), "chars": len(value)}
        if isinstance(value, str) and value.startswith("data:"):
            return {"data_url_sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(), "chars": len(value)}
        lowered = key.lower()
        if isinstance(value, str) and (lowered == "url" or lowered.endswith("_url")):
            return {"url_sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(), "chars": len(value)}
        if isinstance(value, str) and any(marker in lowered for marker in ("token", "secret", "key")):
            return {"secret_sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(), "chars": len(value)}
        if isinstance(value, dict):
            return {k: sanitize(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [sanitize(item, key) for item in value]
        return value

    return sanitize(deepcopy(payload))


def compact_metadata(value: dict[str, Any]) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False)
