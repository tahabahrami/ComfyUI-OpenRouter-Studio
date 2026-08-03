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
from urllib.parse import urlsplit

from aiohttp import web

from .catalog import get_catalog, refresh_catalog
from .config import (
    ConfigurationError,
    delete_stored_api_key,
    key_status,
    store_api_key,
)
from .ledger import get_job, recent_jobs


API_ROOT = "/openrouter_studio"
_ROUTES_REGISTERED = False
_REFRESH_LOCK = asyncio.Lock()
_CREDENTIAL_LOCK = asyncio.Lock()
_MAX_CREDENTIAL_BODY_BYTES = 8_192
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
    request: web.Request, *, allow_empty: bool = False
) -> dict[str, Any]:
    content_length = request.content_length
    if content_length is not None and content_length > _MAX_CREDENTIAL_BODY_BYTES:
        raise _JSONBodyError("JSON body is too large", status=413)
    if not allow_empty and request.content_type != "application/json":
        raise _JSONBodyError("Content-Type must be application/json", status=415)

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.content.iter_chunked(1_024):
        total += len(chunk)
        if total > _MAX_CREDENTIAL_BODY_BYTES:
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


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    """Project a ledger row without prompts, hashes, or local absolute paths."""

    output_path = job.get("output_path")
    output_name = Path(str(output_path)).name if output_path else None
    return {
        "local_job_id": job.get("local_job_id"),
        "provider_job_id": job.get("provider_job_id"),
        "media_type": job.get("media_type"),
        "model_id": job.get("model_id"),
        "status": job.get("status"),
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
        "output_name": output_name,
        "has_output": bool(output_path),
        "estimated_cost": job.get("estimated_cost"),
        "actual_cost": job.get("actual_cost"),
        "error": _safe_error(job.get("error")),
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
    ("GET", f"{API_ROOT}/jobs", get_jobs_handler),
    ("GET", f"{API_ROOT}/jobs/{{identifier}}", get_job_handler),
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
    "disconnect_credentials_handler",
    "get_catalog_handler",
    "get_job_handler",
    "get_jobs_handler",
    "get_status_handler",
    "refresh_catalog_handler",
    "register_routes",
]
