from __future__ import annotations

import asyncio
import json
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from .client import OpenRouterClient
from .config import data_directory


CATALOG_VERSION = 1
ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT_PATH = ROOT / "snapshots" / "catalog.json"
_LOCK = threading.RLock()
_MEMORY: dict[str, Any] | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def cache_path() -> Path:
    return data_directory() / "catalog_cache.json"


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="catalog.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def _fetch_json_sync(url: str, timeout: float = 8.0) -> dict[str, Any]:
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "ComfyUI-OpenRouter-Studio/0.1",
        },
    )
    with urlopen(request, timeout=timeout) as response:  # nosec B310 - URL is a fixed OpenRouter URL
        value = json.loads(response.read().decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Catalogue response was not a JSON object")
    return value


def _merge_models(
    live: list[dict[str, Any]], snapshot: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    snapshot_by_id = {
        str(item.get("id")): item for item in snapshot if isinstance(item, dict) and item.get("id")
    }
    merged: list[dict[str, Any]] = []
    for item in live:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        prior = snapshot_by_id.pop(str(item["id"]), {})
        combined = dict(prior)
        combined.update(item)
        merged.append(combined)
    # Preserve removed models as tombstones so old workflows continue to deserialize.
    for item in snapshot_by_id.values():
        tombstone = dict(item)
        tombstone["deprecated"] = True
        merged.append(tombstone)
    return merged


def _merge_catalog(live: dict[str, Any], snapshot: dict[str, Any] | None) -> dict[str, Any]:
    snapshot = snapshot or {}
    images = _merge_models(live.get("images", []), snapshot.get("images", []))
    videos = _merge_models(live.get("videos", []), snapshot.get("videos", []))
    return {
        "schema_version": CATALOG_VERSION,
        "fetched_at": live.get("fetched_at", _utc_now()),
        "source": live.get("source", "live"),
        "images": images,
        "videos": videos,
    }


def _live_catalog_sync() -> dict[str, Any]:
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="openrouter-catalog") as pool:
        image_future = pool.submit(_fetch_json_sync, "https://openrouter.ai/api/v1/images/models")
        video_future = pool.submit(_fetch_json_sync, "https://openrouter.ai/api/v1/videos/models")
        image_body = image_future.result()
        video_body = video_future.result()
    images = image_body.get("data", [])
    videos = video_body.get("data", [])
    if not isinstance(images, list) or not isinstance(videos, list) or not images or not videos:
        raise ValueError("OpenRouter returned an empty or invalid media catalogue")
    return {
        "schema_version": CATALOG_VERSION,
        "fetched_at": _utc_now(),
        "source": "live OpenRouter catalogue",
        "images": images,
        "videos": videos,
    }


def get_catalog(*, force_refresh: bool = False) -> dict[str, Any]:
    global _MEMORY
    with _LOCK:
        if _MEMORY is not None and not force_refresh:
            return _MEMORY
        snapshot = _read_json(SNAPSHOT_PATH)
        cache = _read_json(cache_path())
        offline = os.environ.get("OPENROUTER_STUDIO_OFFLINE", "").lower() in {"1", "true", "yes"}
        if not offline:
            try:
                live = _live_catalog_sync()
                merged = _merge_catalog(live, snapshot)
                _write_json(cache_path(), merged)
                _MEMORY = merged
                return merged
            except Exception:
                pass
        if cache and cache.get("images") and cache.get("videos"):
            _MEMORY = _merge_catalog(cache, snapshot)
            _MEMORY["source"] = "cached catalogue"
            return _MEMORY
        if snapshot and snapshot.get("images") and snapshot.get("videos"):
            _MEMORY = dict(snapshot)
            _MEMORY["source"] = "bundled catalogue snapshot"
            return _MEMORY
        raise RuntimeError(
            "OpenRouter catalogue is unavailable and no bundled snapshot exists. "
            "Connect to the internet once or run scripts/update_catalog.py."
        )


async def refresh_catalog() -> dict[str, Any]:
    global _MEMORY
    client = OpenRouterClient(require_key=False, timeout=30)
    images, videos = await asyncio.gather(client.image_models(), client.video_models())
    snapshot = _read_json(SNAPSHOT_PATH)
    live = {
        "schema_version": CATALOG_VERSION,
        "fetched_at": _utc_now(),
        "source": "live OpenRouter catalogue",
        "images": images,
        "videos": videos,
    }
    merged = _merge_catalog(live, snapshot)
    with _LOCK:
        _write_json(cache_path(), merged)
        _MEMORY = merged
    return merged


def models(media_type: str) -> list[dict[str, Any]]:
    key = "images" if media_type == "image" else "videos"
    return [item for item in get_catalog().get(key, []) if isinstance(item, dict)]


def model_by_id(media_type: str, model_id: str) -> dict[str, Any] | None:
    return next((item for item in models(media_type) if item.get("id") == model_id), None)


def provider_tags(model: dict[str, Any]) -> list[str]:
    tags: list[str] = []
    for tag in model.get("provider_tags", []) or []:
        if tag and str(tag) not in tags:
            tags.append(str(tag))
    details = model.get("endpoint_details", {})
    endpoints = details.get("endpoints", []) if isinstance(details, dict) else []
    if not endpoints and isinstance(details, dict):
        data = details.get("data", {})
        endpoints = data.get("endpoints", []) if isinstance(data, dict) else []
    for endpoint in endpoints or []:
        if not isinstance(endpoint, dict):
            continue
        tag = endpoint.get("provider_tag") or endpoint.get("tag") or endpoint.get("provider_slug")
        if tag and str(tag) not in tags:
            tags.append(str(tag))
    return tags


def provider_slugs(model: dict[str, Any]) -> list[str]:
    slugs: list[str] = []
    for slug in model.get("provider_slugs", []) or []:
        if slug and str(slug) not in slugs:
            slugs.append(str(slug))
    details = model.get("endpoint_details", {})
    endpoints = details.get("endpoints", []) if isinstance(details, dict) else []
    if not endpoints and isinstance(details, dict):
        data = details.get("data", {})
        endpoints = data.get("endpoints", []) if isinstance(data, dict) else []
    for endpoint in endpoints or []:
        if not isinstance(endpoint, dict):
            continue
        slug = endpoint.get("provider_slug") or endpoint.get("tag")
        if slug and str(slug) not in slugs:
            slugs.append(str(slug))
    return slugs


def provider_slug_for_route(model: dict[str, Any], route_tag: str | None) -> str | None:
    details = model.get("endpoint_details", {})
    endpoints = details.get("endpoints", []) if isinstance(details, dict) else []
    if not endpoints and isinstance(details, dict):
        data = details.get("data", {})
        endpoints = data.get("endpoints", []) if isinstance(data, dict) else []
    if route_tag:
        for endpoint in endpoints or []:
            if not isinstance(endpoint, dict):
                continue
            tag = endpoint.get("provider_tag") or endpoint.get("tag")
            if str(tag) == route_tag:
                slug = endpoint.get("provider_slug") or endpoint.get("tag")
                return str(slug) if slug else None
    slugs = provider_slugs(model)
    return slugs[0] if slugs else None


def passthrough_parameters(model: dict[str, Any]) -> list[str]:
    names = {
        str(name)
        for name in (model.get("allowed_passthrough_parameters") or [])
        if name
    }
    details = model.get("endpoint_details", {})
    endpoints = details.get("endpoints", []) if isinstance(details, dict) else []
    if not endpoints and isinstance(details, dict):
        data = details.get("data", {})
        endpoints = data.get("endpoints", []) if isinstance(data, dict) else []
    for endpoint in endpoints or []:
        if not isinstance(endpoint, dict):
            continue
        for name in endpoint.get("allowed_passthrough_parameters", []) or []:
            if name:
                names.add(str(name))
    return sorted(names)
