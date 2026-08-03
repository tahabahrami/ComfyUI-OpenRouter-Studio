from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import Any


DEFAULT_SENTINEL = "provider default"


# OpenRouter publishes the allowed names but not always their types. Friendly controls are
# provided only where upstream documentation is sufficiently clear. The JSON escape hatch
# remains available for every live allowlisted parameter.
PASSTHROUGH_SPECS: dict[str, dict[str, Any]] = {
    # Shared/video controls
    "aigc_watermark": {
        "kind": "tri_bool",
        "description": "Add the provider's AI-generated-content watermark.",
    },
    "watermark": {
        "kind": "tri_bool",
        "description": "Add the provider watermark.",
    },
    "negative_prompt": {
        "kind": "string",
        "multiline": True,
        "description": "Provider-native negative prompt.",
    },
    "negativePrompt": {
        "kind": "string",
        "multiline": True,
        "description": "Google provider-native negative prompt.",
    },
    "cfg_scale": {
        "kind": "float_sentinel",
        "sentinel": -1.0,
        "min": -1.0,
        "max": 1.0,
        "step": 0.01,
        "description": "Kling prompt adherence (0–1); -1 leaves the provider default.",
    },
    "prompt_optimizer": {
        "kind": "tri_bool",
        "description": "Enable MiniMax prompt optimization.",
    },
    "fast_pretreatment": {
        "kind": "tri_bool",
        "description": "Enable MiniMax fast prompt pretreatment.",
    },
    "prompt_extend": {
        "kind": "tri_bool",
        "description": "Enable provider prompt expansion.",
    },
    "enable_prompt_expansion": {
        "kind": "tri_bool",
        "description": "Enable provider prompt expansion.",
    },
    "enhancePrompt": {
        "kind": "tri_bool",
        "description": "Let Google enhance the prompt before generation.",
    },
    "audio": {
        "kind": "tri_bool",
        "description": "Provider-specific audio generation switch.",
    },
    "personGeneration": {
        "kind": "enum",
        "options": ["allow_adult", "dont_allow", "disallow", "ALLOW", "BLOCK"],
        "description": "Google person-generation policy. Accepted spelling can vary by endpoint.",
    },
    "aspectRatio": {
        "kind": "enum",
        "options": ["16:9", "9:16"],
        "description": "Google provider aspect-ratio override; normally use the normalized control.",
    },
    "conditioningScale": {
        "kind": "number_text",
        "description": "Google conditioning scale. OpenRouter advertises the key but no stable range.",
    },
    "contentModeration": {
        "kind": "content_moderation",
        "options": ["auto", "low"],
        "description": "Runway public-figure moderation threshold.",
    },
    "keyframes": {
        "kind": "json",
        "description": "Runway keyframes JSON array (up to five timed guidance images).",
    },
    "req_key": {
        "kind": "string",
        "description": "Seedance provider request key. Leave blank unless your endpoint documents it.",
    },
    "shot_type": {
        "kind": "enum",
        "options": ["single", "multi"],
        "description": "Wan shot structure hint.",
    },
    "ratio": {
        "kind": "enum",
        "options": ["16:9", "9:16", "1:1", "4:3", "3:4"],
        "description": "Wan provider ratio override; normally use the normalized control.",
    },
    "last_image": {"kind": "json", "description": "AtlasCloud last-image adapter value."},
    "video": {"kind": "json", "description": "AtlasCloud video adapter value."},
    "videos": {"kind": "json", "description": "AtlasCloud videos adapter JSON array."},
    "images": {"kind": "json", "description": "AtlasCloud images adapter JSON array."},
    "size": {"kind": "string", "description": "Provider-native size override."},
    "quality": {
        "kind": "json_scalar",
        "description": "Provider quality value; accepted values are not published by OpenRouter.",
    },
    "style": {
        "kind": "json_scalar",
        "description": "Provider style name/value.",
    },
    # Image endpoint controls
    "moderation": {
        "kind": "enum",
        "options": ["auto", "low"],
        "description": "OpenAI image moderation level.",
    },
    "steps": {
        "kind": "int_sentinel",
        "sentinel": 0,
        "min": 0,
        "max": 50,
        "description": "FLUX inference steps (1–50); 0 leaves the provider default.",
    },
    "guidance": {
        "kind": "number_text",
        "description": "FLUX guidance value. Endpoint-specific range; commonly 1.5–10.",
    },
    "safety_tolerance": {
        "kind": "int_sentinel",
        "sentinel": -1,
        "min": -1,
        "max": 5,
        "description": "FLUX safety tolerance (0–5); -1 leaves the provider default.",
    },
    "creativity": {
        "kind": "enum",
        "options": ["raw", "low", "medium", "high"],
        "description": "Krea creativity preset.",
    },
    "intensity": {
        "kind": "number_text",
        "description": "Krea intensity (-100–100). Blank leaves the provider default.",
    },
    "complexity": {
        "kind": "number_text",
        "description": "Krea complexity (-100–100). Blank leaves the provider default.",
    },
    "movement": {
        "kind": "number_text",
        "description": "Krea movement (-100–100). Blank leaves the provider default.",
    },
    "strength": {
        "kind": "number_text",
        "description": "Provider reference/edit strength. Endpoint-specific range.",
    },
    "styles": {"kind": "json", "description": "Krea styles JSON array."},
    "image_style_references": {
        "kind": "json",
        "description": "Krea image style references JSON array.",
    },
    "moodboards": {"kind": "json", "description": "Krea moodboards JSON array."},
    "controls": {"kind": "json", "description": "Recraft controls JSON object."},
    "text_layout": {"kind": "json", "description": "Recraft text-layout JSON array."},
    "font_inputs": {"kind": "json", "description": "Riverflow font inputs JSON value."},
    "cachedContent": {
        "kind": "string",
        "description": "Gemini cached-content resource name.",
    },
}


def special_input_id(parameter: str) -> str:
    return "special__" + re.sub(r"[^A-Za-z0-9_]", "_", parameter)


def spec_for(parameter: str) -> dict[str, Any]:
    return PASSTHROUGH_SPECS.get(
        parameter,
        {
            "kind": "json_scalar",
            "description": (
                "Live OpenRouter passthrough key. Its provider schema is not published; "
                "enter a JSON scalar/object/array or leave blank."
            ),
        },
    )


def _parse_json_text(raw: Any, *, parameter: str, scalar_only: bool = False) -> Any:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    if not text:
        return None
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        if scalar_only:
            return text
        raise ValueError(f"Provider option {parameter!r} must be valid JSON") from None
    if scalar_only and isinstance(value, (dict, list)):
        raise ValueError(f"Provider option {parameter!r} must be a scalar value")
    return value


def parse_special_values(model_config: dict[str, Any], allowed: list[str]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for parameter in allowed:
        input_id = special_input_id(parameter)
        if input_id not in model_config:
            continue
        raw = model_config.get(input_id)
        spec = spec_for(parameter)
        kind = spec["kind"]
        value: Any = None
        if kind == "tri_bool":
            if raw == DEFAULT_SENTINEL or raw is None:
                continue
            value = raw is True or str(raw).lower() == "true"
        elif kind == "enum":
            if raw in {None, "", DEFAULT_SENTINEL}:
                continue
            value = raw
        elif kind == "content_moderation":
            if raw in {None, "", DEFAULT_SENTINEL}:
                continue
            value = {"publicFigureThreshold": raw}
        elif kind in {"string", "json_scalar", "number_text", "json"}:
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                continue
            if kind == "string":
                value = str(raw).strip()
            elif kind == "json_scalar":
                value = _parse_json_text(raw, parameter=parameter, scalar_only=True)
            elif kind == "number_text":
                value = _parse_json_text(raw, parameter=parameter, scalar_only=True)
                if not isinstance(value, (int, float)) or isinstance(value, bool):
                    raise ValueError(f"Provider option {parameter!r} must be numeric")
            else:
                value = _parse_json_text(raw, parameter=parameter)
        elif kind in {"float_sentinel", "int_sentinel"}:
            sentinel = spec.get("sentinel")
            if raw is None or raw == sentinel:
                continue
            value = float(raw) if kind == "float_sentinel" else int(raw)
        if value is not None:
            result[parameter] = value
    return result


def parse_provider_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"provider_options_json is invalid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("provider_options_json must contain a JSON object")
    return value


def _deep_merge(target: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(target)
    for key, value in source.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def build_provider_payload(
    *,
    media_type: str,
    provider_tag: str,
    allowed: list[str],
    friendly_values: dict[str, Any],
    raw_json: dict[str, Any],
    strict: bool,
) -> dict[str, Any] | None:
    if not friendly_values and not raw_json:
        return None
    tag = provider_tag.strip()
    if not tag:
        raise ValueError("Provider options were supplied but no provider tag could be resolved")

    if "options" in raw_json:
        provider = deepcopy(raw_json)
        options = provider.setdefault("options", {})
        if not isinstance(options, dict):
            raise ValueError("provider.options must be a JSON object")
        endpoint_options = options.setdefault(tag, {})
        if not isinstance(endpoint_options, dict):
            raise ValueError(f"provider.options.{tag} must be a JSON object")
        if media_type == "video":
            parameters = endpoint_options.setdefault("parameters", {})
            if not isinstance(parameters, dict):
                raise ValueError(f"provider.options.{tag}.parameters must be a JSON object")
            submitted_keys = set(parameters) | set(friendly_values)
            unknown = sorted(submitted_keys - set(allowed))
            if strict and unknown:
                raise ValueError(
                    f"Provider options not allowlisted for this model: {', '.join(unknown)}"
                )
            parameters.update(friendly_values)
        else:
            submitted_keys = set(endpoint_options) | set(friendly_values)
            unknown = sorted(submitted_keys - set(allowed))
            if strict and unknown:
                raise ValueError(
                    f"Provider options not allowlisted for this model: {', '.join(unknown)}"
                )
            endpoint_options.update(friendly_values)
        return provider

    raw_values = deepcopy(raw_json)
    submitted_keys = set(friendly_values) | set(raw_values)
    unknown = sorted(submitted_keys - set(allowed))
    if strict and unknown:
        raise ValueError(
            f"Provider options not allowlisted for this model: {', '.join(unknown)}. "
            "Disable strict validation only if OpenRouter has just added them."
        )
    parameters = _deep_merge(raw_values, friendly_values)
    endpoint: dict[str, Any]
    if media_type == "video":
        endpoint = {"parameters": parameters}
    else:
        endpoint = parameters
    return {"options": {tag: endpoint}}
