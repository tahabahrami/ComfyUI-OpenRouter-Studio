"""Local ComfyUI HTTP routes for OpenRouter Studio.

Read endpoints expose operational metadata only. Credential changes are accepted
only from the same-origin loopback ComfyUI page and are written immediately to the
private server-side store. No route in this module can submit generation work.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import quote, urlsplit

from aiohttp import web

from .catalog import get_catalog, refresh_catalog
from .config import (
    ConfigurationError,
    delete_stored_api_key,
    key_status,
    store_api_key,
)
from .ledger import get_job, recent_jobs
from .studio_assets import (
    AssetNotFoundError,
    AssetValidationError,
    MAX_IMAGE_BYTES,
    MAX_MASK_BYTES,
    MAX_METADATA_BYTES,
    asset_media_path,
    completed_job_artifact,
    create_asset,
    create_asset_from_job,
    delete_asset,
    get_asset,
    list_assets,
    public_asset,
)
from .techniques import TECHNIQUE_SCHEMA_VERSION, get_techniques


API_ROOT = "/openrouter_studio"
_ROUTES_REGISTERED = False
_REFRESH_LOCK = asyncio.Lock()
_CREDENTIAL_LOCK = asyncio.Lock()
_ASSET_LOCK = asyncio.Lock()
_MAX_CREDENTIAL_BODY_BYTES = 8_192
_MAX_ASSET_JSON_BODY_BYTES = MAX_METADATA_BYTES + 8_192
_MAX_ASSET_MULTIPART_BODY_BYTES = MAX_IMAGE_BYTES + MAX_MASK_BYTES + 64 * 1_024
_OPENROUTER_KEY_PATTERN = re.compile(r"\Ask-or-v1-[A-Za-z0-9_-]{16,256}\Z")

_SECRET_PATTERNS = (
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;]+"),
    re.compile(r"(?i)(api[_ -]?key\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"\bsk-or-v1-[A-Za-z0-9_-]+\b"),
)


def _safe_error(value: Any, *, maximum: int = 1_000) -> str | None:
    """Return a bounded, defensively redacted error string."""

    if value is None:
        return None
    message = str(value).replace("\x00", "").strip()
    for pattern in _SECRET_PATTERNS:
        if pattern.pattern.startswith("\\bsk-"):
            message = pattern.sub("[redacted]", message)
        else:
            message = pattern.sub(r"\1[redacted]", message)
    return message[:maximum]


def _json(payload: Any, *, status: int = 200) -> web.Response:
    return web.json_response(
        payload,
        status=status,
        headers={
            "Cache-Control": "no-store, max-age=0",
            "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Pragma": "no-cache",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        },
    )


def _media_response(
    path: Path,
    *,
    media_type: str,
    force_download: bool = False,
) -> web.FileResponse:
    filename = re.sub(r"[^A-Za-z0-9._-]+", "-", path.name).strip(".-") or "media"
    disposition = "attachment" if force_download else "inline"
    response = web.FileResponse(
        path,
        headers={
            "Cache-Control": "private, no-store, max-age=0",
            "Content-Disposition": f'{disposition}; filename="{filename}"',
            "Content-Security-Policy": "sandbox; default-src 'none'; frame-ancestors 'none'",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Pragma": "no-cache",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        },
    )
    response.content_type = media_type
    return response


def _credentials_public_status() -> dict[str, Any]:
    """Convert credential state to a workflow-safe representation."""

    state = key_status()
    if not state.get("configured"):
        return {
            "configured": False,
            "source": None,
            "message": (
                "Set OPENROUTER_API_KEY before starting ComfyUI, or run the local "
                "OpenRouter Studio configure script. Never put an API key in a workflow."
            ),
        }

    raw_source = str(state.get("source") or "")
    source = "environment" if "environment variable" in raw_source else "secure local file"
    return {"configured": True, "source": source, "message": None}


def _ip_is_loopback(value: str | None) -> bool:
    if not value:
        return False
    candidate = value.strip().strip("[]").split("%", 1)[0]
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return False
    if address.is_loopback:
        return True
    mapped = getattr(address, "ipv4_mapped", None)
    return bool(mapped and mapped.is_loopback)


def _hostname_is_loopback(value: str | None) -> bool:
    if not value:
        return False
    hostname = value.rstrip(".").lower()
    return hostname == "localhost" or _ip_is_loopback(hostname)


def _authority(value: str, scheme: str) -> tuple[str, int] | None:
    """Parse a Host-style authority into a normalized host and effective port."""

    try:
        parsed = urlsplit(f"{scheme}://{value}")
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return None
    if (
        not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        return None
    if port is None:
        port = 443 if scheme == "https" else 80
    return hostname.rstrip(".").lower(), port


def _is_same_origin_local_request(request: web.Request) -> bool:
    """Allow credential mutation only from the loopback ComfyUI browser origin."""

    if request.headers.get("X-OpenRouter-Studio-Setup", "").strip() != "1":
        return False
    if not _ip_is_loopback(getattr(request, "remote", None)):
        return False

    scheme = str(getattr(request, "scheme", "")).lower()
    host_header = request.headers.get("Host", "").strip()
    if scheme not in {"http", "https"} or not host_header:
        return False
    request_authority = _authority(host_header, scheme)
    if request_authority is None or not _hostname_is_loopback(request_authority[0]):
        return False

    origin_header = request.headers.get("Origin", "").strip()
    if not origin_header or origin_header == "null":
        return False
    try:
        origin = urlsplit(origin_header)
        origin_port = origin.port
    except ValueError:
        return False
    if (
        origin.scheme not in {"http", "https"}
        or not origin.hostname
        or origin.username is not None
        or origin.password is not None
        or origin.path not in {"", "/"}
        or origin.query
        or origin.fragment
    ):
        return False
    if origin_port is None:
        origin_port = 443 if origin.scheme == "https" else 80
    origin_authority = (origin.hostname.rstrip(".").lower(), origin_port)
    if origin.scheme != scheme or origin_authority != request_authority:
        return False

    fetch_site = request.headers.get("Sec-Fetch-Site", "").strip().lower()
    return not fetch_site or fetch_site == "same-origin"


def _origin_authority(value: str) -> tuple[str, tuple[str, int]] | None:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    return parsed.scheme, (parsed.hostname.rstrip(".").lower(), port)


def _is_same_origin_studio_read(request: web.Request) -> bool:
    """Accept normal reads from the loopback ComfyUI origin, without a custom header."""

    if not _ip_is_loopback(getattr(request, "remote", None)):
        return False
    scheme = str(getattr(request, "scheme", "")).lower()
    host_header = request.headers.get("Host", "").strip()
    if scheme not in {"http", "https"} or not host_header:
        return False
    request_authority = _authority(host_header, scheme)
    if request_authority is None or not _hostname_is_loopback(request_authority[0]):
        return False

    fetch_site = request.headers.get("Sec-Fetch-Site", "").strip().lower()
    if fetch_site and fetch_site not in {"same-origin", "none"}:
        return False

    origin_header = request.headers.get("Origin", "").strip()
    if origin_header:
        if origin_header == "null":
            return False
        origin = _origin_authority(origin_header)
        if origin is None or origin != (scheme, request_authority):
            return False

    referer_header = request.headers.get("Referer", "").strip()
    if referer_header:
        referer = _origin_authority(referer_header)
        if referer is None or referer != (scheme, request_authority):
            return False
    return True


def _is_same_origin_asset_mutation(request: web.Request) -> bool:
    if request.headers.get("X-OpenRouter-Studio-Asset", "").strip() != "1":
        return False
    if not _is_same_origin_studio_read(request):
        return False
    origin_header = request.headers.get("Origin", "").strip()
    if not origin_header or origin_header == "null":
        return False
    scheme = str(getattr(request, "scheme", "")).lower()
    request_authority = _authority(request.headers.get("Host", "").strip(), scheme)
    origin = _origin_authority(origin_header)
    return request_authority is not None and origin == (scheme, request_authority)


def _studio_request_rejection(
    request: web.Request, *, mutation: bool = False
) -> web.Response | None:
    allowed = (
        _is_same_origin_asset_mutation(request)
        if mutation
        else _is_same_origin_studio_read(request)
    )
    if allowed:
        return None
    return _json(
        {
            "ok": False,
            "error": "Studio media is available only to the same-origin localhost interface.",
        },
        status=403,
    )


def _credential_request_rejection(request: web.Request) -> web.Response | None:
    if _is_same_origin_local_request(request):
        return None
    return _json(
        {
            "ok": False,
            "error": (
                "Credential changes are allowed only from the same-origin localhost "
                "ComfyUI interface."
            ),
        },
        status=403,
    )


class _JSONBodyError(ValueError):
    def __init__(self, message: str, *, status: int):
        super().__init__(message)
        self.status = status


def _object_without_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


async def _read_json_object(
    request: web.Request,
    *,
    allow_empty: bool = False,
    maximum_bytes: int = _MAX_CREDENTIAL_BODY_BYTES,
) -> dict[str, Any]:
    content_length = request.content_length
    if content_length is not None and content_length > maximum_bytes:
        raise _JSONBodyError("JSON body is too large", status=413)
    if not allow_empty and request.content_type != "application/json":
        raise _JSONBodyError("Content-Type must be application/json", status=415)

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.content.iter_chunked(1_024):
        total += len(chunk)
        if total > maximum_bytes:
            raise _JSONBodyError("JSON body is too large", status=413)
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        if allow_empty:
            return {}
        raise _JSONBodyError("A JSON object body is required", status=400)
    if request.content_type != "application/json":
        raise _JSONBodyError("Content-Type must be application/json", status=415)

    try:
        value = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_object_without_duplicate_keys,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise _JSONBodyError("Body must be a valid JSON object", status=400) from exc
    if not isinstance(value, dict):
        raise _JSONBodyError("Body must be a JSON object", status=400)
    return value


class _AssetBodyError(ValueError):
    def __init__(self, message: str, *, status: int = 400):
        super().__init__(message)
        self.status = status


async def _read_multipart_part(part: Any, *, maximum_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await part.read_chunk(size=64 * 1_024)
        if not chunk:
            break
        total += len(chunk)
        if total > maximum_bytes:
            raise _AssetBodyError("Asset upload exceeds its byte limit", status=413)
        chunks.append(chunk)
    return b"".join(chunks)


async def _read_asset_multipart(request: web.Request) -> dict[str, Any]:
    content_length = request.content_length
    if (
        content_length is not None
        and content_length > _MAX_ASSET_MULTIPART_BODY_BYTES
    ):
        raise _AssetBodyError("Asset upload is too large", status=413)
    if request.content_type != "multipart/form-data":
        raise _AssetBodyError(
            "Asset creation requires multipart/form-data or application/json",
            status=415,
        )
    try:
        reader = await request.multipart()
    except Exception as exc:
        raise _AssetBodyError("Asset upload is not valid multipart data") from exc

    allowed = {"image", "mask", "name", "kind", "source_job_id", "metadata"}
    values: dict[str, Any] = {}
    for _index in range(7):
        try:
            part = await reader.next()
        except Exception as exc:
            raise _AssetBodyError("Asset upload is not valid multipart data") from exc
        if part is None:
            break
        field = str(getattr(part, "name", "") or "")
        if field not in allowed:
            raise _AssetBodyError("Asset upload contains an unsupported field")
        if field in values:
            raise _AssetBodyError("Asset upload contains a duplicate field")
        if field in {"image", "mask"}:
            maximum = MAX_IMAGE_BYTES if field == "image" else MAX_MASK_BYTES
            values[field] = await _read_multipart_part(part, maximum_bytes=maximum)
            values[f"{field}_media_type"] = str(
                getattr(part, "headers", {}).get("Content-Type", "")
            )
        else:
            raw = await _read_multipart_part(part, maximum_bytes=MAX_METADATA_BYTES)
            try:
                values[field] = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise _AssetBodyError("Asset text fields must be UTF-8") from exc
    else:
        raise _AssetBodyError("Asset upload contains too many fields")

    try:
        extra = await reader.next()
    except Exception as exc:
        raise _AssetBodyError("Asset upload is not valid multipart data") from exc
    if extra is not None:
        raise _AssetBodyError("Asset upload contains too many fields")

    metadata_text = str(values.get("metadata") or "").strip()
    if metadata_text:
        try:
            metadata = json.loads(
                metadata_text,
                object_pairs_hook=_object_without_duplicate_keys,
            )
        except (json.JSONDecodeError, ValueError) as exc:
            raise _AssetBodyError("metadata must be a valid JSON object") from exc
        if not isinstance(metadata, dict):
            raise _AssetBodyError("metadata must be a JSON object")
        values["metadata"] = metadata
    else:
        values["metadata"] = {}
    return values


def _environment_credential_active() -> bool:
    return bool(os.environ.get("OPENROUTER_API_KEY", "").strip())


def _environment_managed_response(*, disconnect: bool) -> web.Response:
    action = (
        "cannot be removed by the browser. Unset it and restart ComfyUI"
        if disconnect
        else (
            "takes precedence over the local credential store. Update the environment "
            "variable and restart ComfyUI instead"
        )
    )
    return _json(
        {
            "ok": False,
            "error": f"OPENROUTER_API_KEY is active and {action}.",
            "credentials": {"configured": True, "source": "environment"},
        },
        status=409,
    )


async def configure_credentials_handler(request: web.Request) -> web.Response:
    rejection = _credential_request_rejection(request)
    if rejection is not None:
        return rejection

    try:
        body = await _read_json_object(request)
    except _JSONBodyError as exc:
        return _json({"ok": False, "error": str(exc)}, status=exc.status)
    if "api_key" not in body or not set(body).issubset({"api_key", "replace"}):
        return _json(
            {
                "ok": False,
                "error": "JSON body accepts only api_key and optional replace fields",
            },
            status=400,
        )
    replace = body.get("replace", False)
    if "replace" in body and replace is not True:
        return _json(
            {"ok": False, "error": "replace, when supplied, must be true"},
            status=400,
        )
    api_key = body.get("api_key")
    if not isinstance(api_key, str) or not _OPENROUTER_KEY_PATTERN.fullmatch(api_key):
        return _json(
            {
                "ok": False,
                "error": (
                    "api_key must be a current OpenRouter key beginning with sk-or-v1- "
                    "and must not contain whitespace"
                ),
            },
            status=400,
        )

    try:
        async with _CREDENTIAL_LOCK:
            if _environment_credential_active():
                return _environment_managed_response(disconnect=False)
            current_status = await asyncio.to_thread(key_status)
            if current_status.get("configured") and replace is not True:
                return _json(
                    {
                        "ok": False,
                        "error": (
                            "A local OpenRouter credential already exists. Resubmit with "
                            "replace set to true to replace it explicitly."
                        ),
                        "credentials": {
                            "configured": True,
                            "source": "secure local file",
                        },
                        "requires_replace": True,
                    },
                    status=409,
                )
            await asyncio.to_thread(store_api_key, api_key)
    except ConfigurationError:
        return _json(
            {
                "ok": False,
                "error": (
                    "The secure credential store could not be updated. Ensure any existing "
                    "credential file is valid and restricted to mode 600, then try again."
                ),
            },
            status=409,
        )
    except OSError:
        return _json(
            {
                "ok": False,
                "error": (
                    "The secure credential store could not be written. Check the ComfyUI "
                    "user-directory permissions and try again."
                ),
            },
            status=500,
        )
    except Exception:
        return _json(
            {"ok": False, "error": "The credential could not be saved securely"},
            status=500,
        )

    return _json(
        {
            "ok": True,
            "credentials": {"configured": True, "source": "secure local file"},
            "message": "OpenRouter credential saved securely",
        }
    )


async def disconnect_credentials_handler(request: web.Request) -> web.Response:
    rejection = _credential_request_rejection(request)
    if rejection is not None:
        return rejection

    try:
        body = await _read_json_object(request)
    except _JSONBodyError as exc:
        return _json({"ok": False, "error": str(exc)}, status=exc.status)
    if set(body) != {"confirm"} or body.get("confirm") is not True:
        return _json(
            {
                "ok": False,
                "error": "DELETE requires the exact JSON body {\"confirm\": true}",
            },
            status=400,
        )

    try:
        async with _CREDENTIAL_LOCK:
            if _environment_credential_active():
                return _environment_managed_response(disconnect=True)
            removed = await asyncio.to_thread(delete_stored_api_key)
    except ConfigurationError:
        return _json(
            {
                "ok": False,
                "error": (
                    "The secure credential store could not be read. Restrict the existing "
                    "credential file to mode 600, then try again."
                ),
            },
            status=409,
        )
    except OSError:
        return _json(
            {"ok": False, "error": "The stored credential could not be removed"},
            status=500,
        )
    except Exception:
        return _json(
            {"ok": False, "error": "The credential could not be disconnected securely"},
            status=500,
        )

    return _json(
        {
            "ok": True,
            "credentials": {"configured": False, "source": None},
            "removed": removed,
            "message": (
                "OpenRouter credential removed"
                if removed
                else "No stored OpenRouter credential was present"
            ),
        }
    )


def _catalog_summary(catalog: dict[str, Any]) -> dict[str, Any]:
    images = catalog.get("images", [])
    videos = catalog.get("videos", [])
    return {
        "available": True,
        "schema_version": catalog.get("schema_version"),
        "fetched_at": catalog.get("fetched_at"),
        "source": catalog.get("source"),
        "counts": {
            "images": len(images) if isinstance(images, list) else 0,
            "videos": len(videos) if isinstance(videos, list) else 0,
        },
    }


_PUBLIC_REFERENCE_ROLES = {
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
_PUBLIC_REFERENCE_MENTIONS = {"explicit", "guided", "context"}
_PUBLIC_REFERENCE_ASSET_ID = re.compile(
    r"\A[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z"
)
_PUBLIC_REFERENCE_SLOT = re.compile(
    r"\A(?:first_frame|last_frame|input_references|reference_(?:image|video|audio)s?(?:_\d{1,2})?)\Z"
)
_PUBLIC_REFERENCE_HASH = re.compile(r"\A[0-9a-f]{64}\Z")


def _public_manifest_items(value: Any) -> list[dict[str, Any]]:
    """Re-project stored manifest rows because ledger content is untrusted input."""

    if not isinstance(value, list):
        return []
    items: list[dict[str, Any]] = []
    seen: set[int] = set()
    for raw in value[:64]:
        if len(items) >= 16 or not isinstance(raw, dict):
            continue
        ordinal = raw.get("ordinal")
        if (
            isinstance(ordinal, bool)
            or not isinstance(ordinal, int)
            or not 1 <= ordinal <= 16
            or ordinal in seen
        ):
            continue
        item: dict[str, Any] = {"ordinal": ordinal}
        asset_id = raw.get("asset_id")
        if isinstance(asset_id, str) and _PUBLIC_REFERENCE_ASSET_ID.fullmatch(asset_id):
            item["asset_id"] = asset_id
        role = raw.get("role")
        if isinstance(role, str) and role in _PUBLIC_REFERENCE_ROLES:
            item["role"] = role
        mention = raw.get("mention")
        if isinstance(mention, str) and mention in _PUBLIC_REFERENCE_MENTIONS:
            item["mention"] = mention
        input_slot = raw.get("input_slot")
        if isinstance(input_slot, str) and _PUBLIC_REFERENCE_SLOT.fullmatch(input_slot):
            item["input_slot"] = input_slot
        if len(item) == 1:
            continue
        items.append(item)
        seen.add(ordinal)
    return items


def _has_redacted_url(value: Any) -> bool:
    """Recognize a URL that passed through payload redaction without returning it."""

    if not isinstance(value, dict):
        return False
    characters = value.get("chars")
    if isinstance(characters, bool) or not isinstance(characters, int) or characters <= 0:
        return False
    for key in ("data_url_sha256", "url_sha256"):
        digest = value.get(key)
        if isinstance(digest, str) and _PUBLIC_REFERENCE_HASH.fullmatch(digest):
            return True
    return False


def _submission_evidence(job: dict[str, Any], *, available: bool) -> str:
    if not available:
        return "unknown"
    status = str(job.get("status") or "").strip().lower()
    if status == "prepared":
        return "not_started"
    if status == "submitting":
        return "dispatch_started"
    if status == "submission_unknown":
        return "outcome_unknown"
    if job.get("provider_job_id") or status in {
        "cancelled",
        "completed",
        "completed_decode_failed",
        "expired",
        "failed",
        "local_io_failed",
        "pending",
        "polling",
        "polling_interrupted",
        "polling_timeout",
        "processing",
        "queued",
        "running",
    }:
        return "provider_responded"
    return "unknown"


def _manifest_target_indexes(
    input_slot: str, actual: list[dict[str, Any]], claimed: set[int]
) -> list[int]:
    """Return unclaimed payload references addressed by one sanitized Studio slot."""

    if input_slot in {"first_frame", "last_frame"} or re.fullmatch(
        r"reference_(?:image|video|audio)_\d{1,2}", input_slot
    ):
        return [
            index
            for index, item in enumerate(actual)
            if index not in claimed and item.get("input_slot") == input_slot
        ]

    media_type = None
    if input_slot in {"reference_image", "reference_images"}:
        media_type = "image"
    elif input_slot in {"reference_video", "reference_videos"}:
        media_type = "video"
    elif input_slot in {"reference_audio", "reference_audios"}:
        media_type = "audio"
    if media_type is not None:
        return [
            index
            for index, item in enumerate(actual)
            if index not in claimed
            and item.get("source") == "input_references"
            and item.get("type") == media_type
        ]
    if input_slot == "input_references":
        return [
            index
            for index, item in enumerate(actual)
            if index not in claimed and item.get("source") == "input_references"
        ]
    return []


def _reconcile_reference_manifest(
    actual: list[dict[str, Any]], manifest: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Merge local asset context without treating display order as payload identity.

    New manifests address provider inputs through ``input_slot``. The ordinal is
    retained solely as the user's display order. Ordinal matching remains only as
    a bounded fallback for older manifest rows that did not store a slot.
    """

    claimed: set[int] = set()
    matched_manifest: dict[int, dict[str, Any]] = {}
    unmatched_manifest: list[dict[str, Any]] = []

    for manifest_item in manifest:
        input_slot = manifest_item.get("input_slot")
        candidates = (
            _manifest_target_indexes(input_slot, actual, claimed)
            if isinstance(input_slot, str)
            else []
        )
        target_index = candidates[0] if candidates else None

        # Safe compatibility for manifests written before input_slot existed.
        # Never fall back after a slot failed: that could attach an asset to the
        # wrong provider input when a slot is duplicated or no longer present.
        if target_index is None and input_slot is None:
            legacy_index = manifest_item["ordinal"] - 1
            if 0 <= legacy_index < len(actual) and legacy_index not in claimed:
                target_index = legacy_index

        if target_index is None:
            unmatched_manifest.append(manifest_item)
            continue
        claimed.add(target_index)
        matched_manifest[target_index] = manifest_item

    used_ordinals = {item["ordinal"] for item in manifest}
    reconciled: list[dict[str, Any]] = []
    next_free = 1
    for index, actual_item in enumerate(actual):
        item = dict(actual_item)
        manifest_item = matched_manifest.get(index)
        if manifest_item is not None:
            item["ordinal"] = manifest_item["ordinal"]
            for field in ("asset_id", "role", "mention"):
                if field in manifest_item:
                    item[field] = manifest_item[field]
        else:
            preferred = int(item.pop("_payload_ordinal", index + 1))
            if preferred not in used_ordinals:
                item["ordinal"] = preferred
            else:
                while next_free in used_ordinals:
                    next_free += 1
                item["ordinal"] = next_free
                next_free += 1
        used_ordinals.add(item["ordinal"])
        item.pop("_payload_ordinal", None)
        reconciled.append(item)

    for manifest_item in unmatched_manifest:
        item = {"encoded": False, **manifest_item}
        reconciled.append(item)
    reconciled.sort(key=lambda item: item["ordinal"])
    return reconciled


def _public_reference_summary(job: dict[str, Any]) -> dict[str, Any]:
    """Return safe reference provenance without prompts, URLs, hashes, or sizes."""

    summary = job.get("request_summary")
    available = (
        str(job.get("media_type") or "") in {"image", "video"}
        and isinstance(summary, dict)
        and isinstance(summary.get("model"), str)
        and bool(summary.get("model"))
    )
    if not available:
        return {
            "available": False,
            "attached_count": 0,
            "encoded_count": 0,
            "total": 0,
            "input_count": 0,
            "frame_count": 0,
            "types": [],
            "sources": [],
            "items": [],
            "submission_evidence": "unknown",
        }

    manifest = _public_manifest_items(summary.get("studio_reference_manifest"))
    actual: list[dict[str, Any]] = []
    type_counts = {"image": 0, "video": 0, "audio": 0}

    raw_inputs = summary.get("input_references")
    if isinstance(raw_inputs, list):
        for raw in raw_inputs[:64]:
            if not isinstance(raw, dict):
                continue
            raw_type = raw.get("type")
            media_type = {
                "image_url": "image",
                "video_url": "video",
                "audio_url": "audio",
            }.get(raw_type)
            if media_type is None:
                continue
            type_counts[media_type] += 1
            url_container = raw.get(str(raw_type))
            url_value = url_container.get("url") if isinstance(url_container, dict) else None
            actual.append(
                {
                    "_payload_ordinal": len(actual) + 1,
                    "type": media_type,
                    "source": "input_references",
                    "input_slot": f"reference_{media_type}_{type_counts[media_type]}",
                    "encoded": _has_redacted_url(url_value),
                }
            )

    input_count = len(actual)
    raw_frames = summary.get("frame_images")
    if isinstance(raw_frames, list):
        for raw in raw_frames[:16]:
            if not isinstance(raw, dict) or raw.get("type") != "image_url":
                continue
            frame_type = raw.get("frame_type")
            if frame_type not in {"first_frame", "last_frame"}:
                continue
            image_url = raw.get("image_url")
            url_value = image_url.get("url") if isinstance(image_url, dict) else None
            actual.append(
                {
                    "_payload_ordinal": len(actual) + 1,
                    "type": "image",
                    "source": "frame_images",
                    "input_slot": frame_type,
                    "encoded": _has_redacted_url(url_value),
                }
            )

    frame_count = len(actual) - input_count
    actual = _reconcile_reference_manifest(actual, manifest)

    encoded_items = [item for item in actual if item.get("source") and item.get("encoded")]
    actual_items = [item for item in actual if item.get("source")]
    types = list(dict.fromkeys(str(item["type"]) for item in actual_items))
    sources = list(dict.fromkeys(str(item["source"]) for item in actual_items))
    return {
        "available": True,
        "attached_count": len(manifest),
        "encoded_count": len(encoded_items),
        "total": len(actual_items),
        "input_count": input_count,
        "frame_count": frame_count,
        "types": types,
        "sources": sources,
        "items": actual,
        "submission_evidence": _submission_evidence(job, available=True),
    }


_PUBLIC_JOB_STATUSES = {
    "cancelled",
    "completed",
    "completed_decode_failed",
    "expired",
    "failed",
    "local_io_failed",
    "pending",
    "polling",
    "polling_interrupted",
    "polling_timeout",
    "prepared",
    "processing",
    "queued",
    "resuming",
    "running",
    "submission_unknown",
    "submitting",
}


def _public_job_status(value: Any) -> str:
    status = str(value or "").strip().lower()
    return status if status in _PUBLIC_JOB_STATUSES else "unknown"


def _public_job_error(job: dict[str, Any]) -> str | None:
    """Map private free-form failures to a stable, non-reflective UI message."""

    if job.get("error") is None:
        return None
    status = _public_job_status(job.get("status"))
    messages = {
        "cancelled": "Generation was cancelled.",
        "completed_decode_failed": (
            "The provider completed the job, but the returned media could not be decoded."
        ),
        "expired": "The provider job expired before completion.",
        "failed": "Generation failed. Check OpenRouter activity for provider details.",
        "local_io_failed": (
            "The provider completed the job, but the output could not be saved locally."
        ),
        "polling_interrupted": (
            "Local polling was interrupted. Resume the job to continue checking."
        ),
        "polling_timeout": (
            "Local polling stopped before the provider job finished. Resume it to continue checking."
        ),
        "submission_unknown": (
            "OpenRouter did not return a definitive submission result. Check provider activity before retrying."
        ),
    }
    return messages.get(status, "Generation encountered an error. Check local server logs for details.")


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    """Project a ledger row without prompts, hashes, or local absolute paths."""

    output_path = job.get("output_path")
    output_name = Path(str(output_path)).name if output_path else None
    local_job_id = str(job.get("local_job_id") or "")
    artifact_url = None
    if output_path and job.get("status") == "completed" and local_job_id:
        artifact_url = f"{API_ROOT}/jobs/{quote(local_job_id, safe='')}/artifact"
    return {
        "local_job_id": job.get("local_job_id"),
        "provider_job_id": job.get("provider_job_id"),
        "media_type": job.get("media_type"),
        "model_id": job.get("model_id"),
        "status": _public_job_status(job.get("status")),
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
        "output_name": output_name,
        "has_output": bool(output_path),
        "artifact_url": artifact_url,
        "estimated_cost": job.get("estimated_cost"),
        "actual_cost": job.get("actual_cost"),
        "error": _public_job_error(job),
        "reference_summary": _public_reference_summary(job),
    }


async def get_status_handler(_request: web.Request) -> web.Response:
    payload: dict[str, Any] = {
        "ok": True,
        "service": "ComfyUI OpenRouter Studio",
        "credentials": _credentials_public_status(),
    }
    try:
        catalog = await asyncio.to_thread(get_catalog)
        payload["catalog"] = _catalog_summary(catalog)
    except Exception as exc:  # A status request should still report credential state offline.
        payload["catalog"] = {
            "available": False,
            "message": _safe_error(exc) or "Catalogue is unavailable",
        }
    return _json(payload)


async def get_catalog_handler(request: web.Request) -> web.Response:
    media = request.query.get("media", "").strip().lower()
    model_id = request.query.get("model", "").strip()
    if media not in {"", "image", "video"}:
        return _json({"ok": False, "error": "media must be image or video"}, status=400)
    if len(model_id) > 256:
        return _json({"ok": False, "error": "model identifier is too long"}, status=400)

    try:
        catalog = await asyncio.to_thread(get_catalog)
    except Exception as exc:
        return _json(
            {"ok": False, "error": _safe_error(exc) or "Catalogue is unavailable"},
            status=503,
        )

    keys = ("images", "videos") if not media else (("images",) if media == "image" else ("videos",))
    result: dict[str, Any] = {
        "ok": True,
        "schema_version": catalog.get("schema_version"),
        "fetched_at": catalog.get("fetched_at"),
        "source": catalog.get("source"),
    }
    for key in keys:
        values = catalog.get(key, [])
        models = values if isinstance(values, list) else []
        if model_id:
            models = [
                item
                for item in models
                if isinstance(item, dict) and item.get("id") == model_id
            ]
        result[key] = models
    if model_id and not any(result.get(key) for key in keys):
        return _json({"ok": False, "error": "model was not found"}, status=404)
    return _json(result)


async def get_techniques_handler(_request: web.Request) -> web.Response:
    """Return the immutable built-in Studio recipes.

    Techniques contain only public workflow structure and prompt templates. They
    never include credentials, user prompts, local paths, or provider requests.
    """

    return _json(
        {
            "ok": True,
            "schema_version": TECHNIQUE_SCHEMA_VERSION,
            "techniques": get_techniques(),
        }
    )


async def get_jobs_handler(request: web.Request) -> web.Response:
    raw_limit = request.query.get("limit", "20").strip()
    try:
        limit = int(raw_limit)
    except ValueError:
        return _json({"ok": False, "error": "limit must be an integer"}, status=400)
    if limit < 1 or limit > 100:
        return _json({"ok": False, "error": "limit must be between 1 and 100"}, status=400)
    try:
        jobs = await asyncio.to_thread(recent_jobs, limit)
    except Exception as exc:
        return _json(
            {"ok": False, "error": _safe_error(exc) or "Job ledger is unavailable"},
            status=503,
        )
    return _json({"ok": True, "jobs": [_public_job(job) for job in jobs]})


async def get_job_handler(request: web.Request) -> web.Response:
    identifier = request.match_info.get("identifier", "").strip()
    if not identifier or len(identifier) > 512:
        return _json({"ok": False, "error": "invalid job identifier"}, status=400)
    try:
        job = await asyncio.to_thread(get_job, identifier)
    except Exception as exc:
        return _json(
            {"ok": False, "error": _safe_error(exc) or "Job ledger is unavailable"},
            status=503,
        )
    if job is None:
        return _json({"ok": False, "error": "job was not found"}, status=404)
    return _json({"ok": True, "job": _public_job(job)})


async def get_job_artifact_handler(request: web.Request) -> web.StreamResponse:
    rejection = _studio_request_rejection(request)
    if rejection is not None:
        return rejection
    identifier = request.match_info.get("identifier", "").strip()
    try:
        path, media_type, force_download, _job = await asyncio.to_thread(
            completed_job_artifact, identifier
        )
    except AssetNotFoundError as exc:
        return _json({"ok": False, "error": str(exc)}, status=404)
    except AssetValidationError as exc:
        return _json({"ok": False, "error": str(exc)}, status=409)
    except Exception:
        return _json({"ok": False, "error": "Job artifact is unavailable"}, status=503)
    return _media_response(
        path,
        media_type=media_type,
        force_download=force_download,
    )


async def get_assets_handler(request: web.Request) -> web.Response:
    rejection = _studio_request_rejection(request)
    if rejection is not None:
        return rejection
    raw_limit = request.query.get("limit", "50").strip()
    try:
        limit = int(raw_limit)
    except ValueError:
        return _json({"ok": False, "error": "limit must be an integer"}, status=400)
    if limit < 1 or limit > 100:
        return _json({"ok": False, "error": "limit must be between 1 and 100"}, status=400)
    try:
        assets = await asyncio.to_thread(list_assets, limit)
    except Exception:
        return _json({"ok": False, "error": "Studio asset store is unavailable"}, status=503)
    return _json({"ok": True, "assets": [public_asset(asset) for asset in assets]})


async def get_asset_handler(request: web.Request) -> web.Response:
    rejection = _studio_request_rejection(request)
    if rejection is not None:
        return rejection
    asset_id = request.match_info.get("asset_id", "").strip()
    try:
        asset = await asyncio.to_thread(get_asset, asset_id)
    except AssetValidationError as exc:
        return _json({"ok": False, "error": str(exc)}, status=400)
    except Exception:
        return _json({"ok": False, "error": "Studio asset store is unavailable"}, status=503)
    if asset is None:
        return _json({"ok": False, "error": "Studio asset was not found"}, status=404)
    return _json({"ok": True, "asset": public_asset(asset)})


async def get_asset_media_handler(request: web.Request) -> web.StreamResponse:
    rejection = _studio_request_rejection(request)
    if rejection is not None:
        return rejection
    asset_id = request.match_info.get("asset_id", "").strip()
    part = request.match_info.get("part", "").strip().lower()
    if part not in {"image", "mask"}:
        return _json({"ok": False, "error": "Asset part must be image or mask"}, status=404)
    try:
        asset = await asyncio.to_thread(get_asset, asset_id)
        if asset is None:
            raise AssetNotFoundError("Studio asset was not found")
        path = await asyncio.to_thread(asset_media_path, asset_id, part)
        if path is None:
            raise AssetNotFoundError(f"Studio asset has no {part}")
        media_type = str(asset.get(f"{part}_media_type") or "application/octet-stream")
    except AssetNotFoundError as exc:
        return _json({"ok": False, "error": str(exc)}, status=404)
    except AssetValidationError as exc:
        return _json({"ok": False, "error": str(exc)}, status=400)
    except Exception:
        return _json({"ok": False, "error": "Studio asset media is unavailable"}, status=503)
    return _media_response(path, media_type=media_type)


async def create_asset_handler(request: web.Request) -> web.Response:
    rejection = _studio_request_rejection(request, mutation=True)
    if rejection is not None:
        return rejection
    try:
        if request.content_type == "application/json":
            values = await _read_json_object(
                request,
                maximum_bytes=_MAX_ASSET_JSON_BODY_BYTES,
            )
            allowed = {"source_job_id", "name", "kind", "metadata"}
            if not set(values).issubset(allowed) or "source_job_id" not in values:
                raise _AssetBodyError(
                    "JSON asset creation accepts source_job_id and optional name, kind, metadata"
                )
            image = None
            mask = None
        else:
            values = await _read_asset_multipart(request)
            image = values.get("image")
            mask = values.get("mask")
        for field in ("name", "kind", "source_job_id"):
            if field in values and not isinstance(values[field], str):
                raise _AssetBodyError(f"{field} must be a string")
        metadata = values.get("metadata", {})
        if not isinstance(metadata, dict):
            raise _AssetBodyError("metadata must be a JSON object")

        async with _ASSET_LOCK:
            if isinstance(image, bytes) and image:
                asset = await asyncio.to_thread(
                    create_asset,
                    image=image,
                    image_media_type=values.get("image_media_type"),
                    mask=mask if isinstance(mask, bytes) and mask else None,
                    mask_media_type=values.get("mask_media_type"),
                    name=values.get("name"),
                    kind=values.get("kind"),
                    source_job_id=values.get("source_job_id"),
                    metadata=metadata,
                )
            else:
                if mask:
                    raise _AssetBodyError("A mask upload also requires an image upload")
                source_job_id = str(values.get("source_job_id") or "").strip()
                if not source_job_id:
                    raise _AssetBodyError("An image upload or source_job_id is required")
                asset = await asyncio.to_thread(
                    create_asset_from_job,
                    source_job_id,
                    name=values.get("name"),
                    kind=values.get("kind"),
                    metadata=metadata,
                )
    except _JSONBodyError as exc:
        return _json({"ok": False, "error": str(exc)}, status=exc.status)
    except _AssetBodyError as exc:
        return _json({"ok": False, "error": str(exc)}, status=exc.status)
    except AssetNotFoundError as exc:
        return _json({"ok": False, "error": str(exc)}, status=404)
    except AssetValidationError as exc:
        return _json({"ok": False, "error": str(exc)}, status=400)
    except Exception:
        return _json({"ok": False, "error": "Studio asset could not be saved"}, status=500)
    return _json({"ok": True, "asset": public_asset(asset)}, status=201)


async def delete_asset_handler(request: web.Request) -> web.Response:
    rejection = _studio_request_rejection(request, mutation=True)
    if rejection is not None:
        return rejection
    asset_id = request.match_info.get("asset_id", "").strip()
    try:
        body = await _read_json_object(request)
    except _JSONBodyError as exc:
        return _json({"ok": False, "error": str(exc)}, status=exc.status)
    if set(body) != {"confirm"} or body.get("confirm") is not True:
        return _json(
            {"ok": False, "error": 'DELETE requires the exact JSON body {"confirm": true}'},
            status=400,
        )
    try:
        async with _ASSET_LOCK:
            removed = await asyncio.to_thread(delete_asset, asset_id)
    except AssetValidationError as exc:
        return _json({"ok": False, "error": str(exc)}, status=400)
    except Exception:
        return _json({"ok": False, "error": "Studio asset could not be deleted"}, status=500)
    if not removed:
        return _json({"ok": False, "error": "Studio asset was not found"}, status=404)
    return _json({"ok": True, "asset_id": asset_id, "removed": True})


async def refresh_catalog_handler(_request: web.Request) -> web.Response:
    # This calls public catalogue endpoints only. It cannot create generation jobs.
    async with _REFRESH_LOCK:
        try:
            catalog = await refresh_catalog()
        except Exception as exc:
            return _json(
                {"ok": False, "error": _safe_error(exc) or "Catalogue refresh failed"},
                status=502,
            )
    return _json({"ok": True, "catalog": _catalog_summary(catalog)})


RouteHandler = Callable[[web.Request], Awaitable[web.StreamResponse]]
_ROUTE_SPECS: tuple[tuple[str, str, RouteHandler], ...] = (
    ("GET", f"{API_ROOT}/status", get_status_handler),
    ("GET", f"{API_ROOT}/catalog", get_catalog_handler),
    ("GET", f"{API_ROOT}/techniques", get_techniques_handler),
    ("GET", f"{API_ROOT}/jobs", get_jobs_handler),
    ("GET", f"{API_ROOT}/jobs/{{identifier}}/artifact", get_job_artifact_handler),
    ("GET", f"{API_ROOT}/jobs/{{identifier}}", get_job_handler),
    ("GET", f"{API_ROOT}/assets", get_assets_handler),
    ("POST", f"{API_ROOT}/assets", create_asset_handler),
    ("GET", f"{API_ROOT}/assets/{{asset_id}}", get_asset_handler),
    ("DELETE", f"{API_ROOT}/assets/{{asset_id}}", delete_asset_handler),
    ("GET", f"{API_ROOT}/assets/{{asset_id}}/{{part}}", get_asset_media_handler),
    ("POST", f"{API_ROOT}/credentials", configure_credentials_handler),
    ("DELETE", f"{API_ROOT}/credentials", disconnect_credentials_handler),
    ("POST", f"{API_ROOT}/catalog/refresh", refresh_catalog_handler),
)


def register_routes() -> bool:
    """Register routes once when ComfyUI's PromptServer is available.

    Returning ``False`` is expected during standalone/unit imports. The package
    entrypoint calls this function again when ComfyUI asks for the extension.
    """

    global _ROUTES_REGISTERED
    if _ROUTES_REGISTERED:
        return True
    try:
        from server import PromptServer  # type: ignore
    except (ImportError, ModuleNotFoundError):
        return False

    prompt_server = getattr(PromptServer, "instance", None)
    routes = getattr(prompt_server, "routes", None)
    if routes is None:
        return False

    existing: set[tuple[str, str]] = set()
    try:
        for route in routes:
            method = str(getattr(route, "method", "")).upper()
            path = str(getattr(route, "path", ""))
            if method and path:
                existing.add((method, path))
    except TypeError:
        existing = set()

    for method, path, handler in _ROUTE_SPECS:
        if (method, path) not in existing:
            routes.route(method, path)(handler)
    _ROUTES_REGISTERED = True
    return True


__all__ = [
    "API_ROOT",
    "configure_credentials_handler",
    "create_asset_handler",
    "delete_asset_handler",
    "disconnect_credentials_handler",
    "get_asset_handler",
    "get_asset_media_handler",
    "get_assets_handler",
    "get_catalog_handler",
    "get_job_artifact_handler",
    "get_job_handler",
    "get_jobs_handler",
    "get_status_handler",
    "get_techniques_handler",
    "refresh_catalog_handler",
    "register_routes",
]
