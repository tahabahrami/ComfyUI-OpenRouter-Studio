#!/usr/bin/env python3
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiohttp


ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "snapshots" / "catalog.json"
BASE = "https://openrouter.ai/api/v1"


async def fetch_json(session: aiohttp.ClientSession, url: str) -> dict[str, Any]:
    async with session.get(url, headers={"Accept": "application/json"}) as response:
        response.raise_for_status()
        value = await response.json()
    if not isinstance(value, dict):
        raise TypeError(f"Expected an object from {url}")
    return value


async def fetch_endpoint_details(
    session: aiohttp.ClientSession,
    semaphore: asyncio.Semaphore,
    model: dict[str, Any],
    media_type: str,
) -> None:
    model_id = str(model["id"])
    if media_type == "image":
        endpoint_url = model.get("endpoints") or f"/api/v1/images/models/{model_id}/endpoints"
        url = endpoint_url if str(endpoint_url).startswith("https://") else f"https://openrouter.ai{endpoint_url}"
    else:
        safe_id = "/".join(quote(part, safe="") for part in model_id.split("/"))
        url = f"{BASE}/models/{safe_id}/endpoints"
    async with semaphore:
        try:
            details = await fetch_json(session, url)
        except Exception as exc:
            model["endpoint_refresh_error"] = str(exc)
            return
    model["endpoint_details"] = details
    endpoints = details.get("endpoints")
    if not isinstance(endpoints, list):
        data = details.get("data", {})
        endpoints = data.get("endpoints", []) if isinstance(data, dict) else []
    tags: list[str] = []
    slugs: list[str] = []
    for endpoint in endpoints or []:
        if not isinstance(endpoint, dict):
            continue
        tag = endpoint.get("provider_tag") or endpoint.get("tag")
        if tag and str(tag) not in tags:
            tags.append(str(tag))
        slug = endpoint.get("provider_slug") or endpoint.get("tag")
        if slug and str(slug) not in slugs:
            slugs.append(str(slug))
    model["provider_tags"] = tags
    model["provider_slugs"] = slugs


async def main_async() -> int:
    timeout = aiohttp.ClientTimeout(total=120, connect=20)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        image_body, video_body, general_video_body = await asyncio.gather(
            fetch_json(session, f"{BASE}/images/models"),
            fetch_json(session, f"{BASE}/videos/models"),
            fetch_json(session, f"{BASE}/models?output_modalities=video"),
        )
        images = [dict(item) for item in image_body.get("data", []) if isinstance(item, dict)]
        videos = [dict(item) for item in video_body.get("data", []) if isinstance(item, dict)]
        general_video = {
            str(item.get("id")): item
            for item in general_video_body.get("data", [])
            if isinstance(item, dict) and item.get("id")
        }
        for model in videos:
            general = general_video.get(str(model.get("id")), {})
            architecture = general.get("architecture") if isinstance(general, dict) else None
            if isinstance(architecture, dict):
                model["architecture"] = architecture
        semaphore = asyncio.Semaphore(8)
        await asyncio.gather(
            *(fetch_endpoint_details(session, semaphore, model, "image") for model in images),
            *(fetch_endpoint_details(session, semaphore, model, "video") for model in videos),
        )

    snapshot = {
        "schema_version": 1,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "source": "bundled live OpenRouter catalogue snapshot",
        "images": images,
        "videos": videos,
    }
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {len(images)} image models and {len(videos)} video models to {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
