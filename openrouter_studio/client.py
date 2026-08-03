from __future__ import annotations

import asyncio
import json
import os
import random
from pathlib import Path
from typing import Any, Awaitable, Callable, TypeVar
from urllib.parse import quote

import aiohttp

from .config import attribution_headers, resolve_api_key


BASE_URL = "https://openrouter.ai/api/v1"
T = TypeVar("T")


class OpenRouterAPIError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, code: Any = None):
        super().__init__(message)
        self.status = status
        self.code = code


def _error_message(payload: Any, fallback: str) -> tuple[str, Any]:
    if isinstance(payload, dict):
        error = payload.get("error", payload)
        if isinstance(error, dict):
            return str(error.get("message") or fallback), error.get("code")
        if isinstance(error, str):
            return error, None
    return fallback, None


class OpenRouterClient:
    def __init__(self, *, timeout: float = 120.0, require_key: bool = True):
        self.timeout = max(5.0, float(timeout))
        self.api_key = ""
        if require_key:
            self.api_key, _ = resolve_api_key()

    def _headers(self, *, auth: bool, content_type: str | None = "application/json") -> dict[str, str]:
        headers = attribution_headers()
        if auth:
            if not self.api_key:
                self.api_key, _ = resolve_api_key()
            headers["Authorization"] = f"Bearer {self.api_key}"
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        auth: bool = True,
        retries: int = 0,
    ) -> dict[str, Any]:
        url = path if path.startswith("https://") else f"{BASE_URL}/{path.lstrip('/')}"
        if not url.startswith(f"{BASE_URL}/") and url != BASE_URL:
            raise OpenRouterAPIError("Refusing to call a non-OpenRouter API URL")
        timeout = aiohttp.ClientTimeout(total=self.timeout, connect=min(20.0, self.timeout))
        last_error: Exception | None = None
        for attempt in range(retries + 1):
            try:
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.request(
                        method,
                        url,
                        headers=self._headers(auth=auth),
                        json=payload,
                    ) as response:
                        raw = await response.text()
                        try:
                            body = json.loads(raw) if raw else {}
                        except json.JSONDecodeError:
                            body = {}
                        if 200 <= response.status < 300:
                            if not isinstance(body, dict):
                                raise OpenRouterAPIError(
                                    "OpenRouter returned an unexpected JSON response",
                                    status=response.status,
                                )
                            return body
                        message, code = _error_message(body, raw[:1000] or response.reason)
                        error = OpenRouterAPIError(message, status=response.status, code=code)
                        if attempt >= retries or response.status not in {408, 429, 500, 502, 503, 504}:
                            raise error
                        retry_after = response.headers.get("Retry-After", "").strip()
                        try:
                            delay = float(retry_after)
                        except ValueError:
                            delay = min(20.0, (2**attempt) + random.random())
                        await asyncio.sleep(max(0.25, min(delay, 30.0)))
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                last_error = exc
                if attempt >= retries:
                    raise OpenRouterAPIError(
                        "OpenRouter request failed before a definitive response was received. "
                        "The request was not retried to avoid duplicate paid work."
                    ) from exc
                await asyncio.sleep(min(20.0, (2**attempt) + random.random()))
        raise OpenRouterAPIError(f"OpenRouter request failed: {last_error}")

    async def image_models(self) -> list[dict[str, Any]]:
        body = await self._request_json("GET", "/images/models", auth=False, retries=2)
        data = body.get("data", [])
        return data if isinstance(data, list) else []

    async def video_models(self) -> list[dict[str, Any]]:
        body = await self._request_json("GET", "/videos/models", auth=False, retries=2)
        data = body.get("data", [])
        return data if isinstance(data, list) else []

    async def model_endpoints(self, model_id: str, *, media_type: str) -> dict[str, Any]:
        safe_id = "/".join(quote(part, safe="") for part in model_id.split("/"))
        if media_type == "image":
            path = f"/images/models/{safe_id}/endpoints"
        else:
            path = f"/models/{safe_id}/endpoints"
        return await self._request_json("GET", path, auth=False, retries=2)

    async def provider_tag(self, model_id: str, *, media_type: str) -> str | None:
        body = await self.model_endpoints(model_id, media_type=media_type)
        endpoints = body.get("endpoints")
        if not isinstance(endpoints, list):
            data = body.get("data", {})
            endpoints = data.get("endpoints", []) if isinstance(data, dict) else []
        for endpoint in endpoints or []:
            if not isinstance(endpoint, dict):
                continue
            tag = endpoint.get("provider_tag") or endpoint.get("tag") or endpoint.get("provider_slug")
            if tag:
                return str(tag)
        return None

    async def provider_slug(self, model_id: str, *, media_type: str) -> str | None:
        body = await self.model_endpoints(model_id, media_type=media_type)
        endpoints = body.get("endpoints")
        if not isinstance(endpoints, list):
            data = body.get("data", {})
            endpoints = data.get("endpoints", []) if isinstance(data, dict) else []
        for endpoint in endpoints or []:
            if not isinstance(endpoint, dict):
                continue
            slug = endpoint.get("provider_slug") or endpoint.get("tag")
            if slug:
                return str(slug)
        return None

    async def generate_image(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Generation POSTs are deliberately never retried: no idempotency contract is documented.
        return await self._request_json("POST", "/images", payload=payload, retries=0)

    async def submit_video(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Generation POSTs are deliberately never retried: a retry could create a second paid job.
        return await self._request_json("POST", "/videos", payload=payload, retries=0)

    async def video_status(self, job_id: str) -> dict[str, Any]:
        safe_job_id = quote(job_id, safe="")
        return await self._request_json("GET", f"/videos/{safe_job_id}", retries=3)

    async def credits(self) -> dict[str, Any]:
        return await self._request_json("GET", "/credits", retries=2)

    async def download_video(
        self,
        job_id: str,
        destination: Path,
        *,
        index: int = 0,
        max_bytes: int = 2_147_483_648,
        progress: Callable[[int, int | None], None] | None = None,
    ) -> tuple[Path, str]:
        safe_job_id = quote(job_id, safe="")
        url = f"{BASE_URL}/videos/{safe_job_id}/content?index={max(0, int(index))}"
        timeout = aiohttp.ClientTimeout(total=max(self.timeout, 600.0), connect=30.0)
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_suffix(destination.suffix + ".part")
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.get(url, headers=self._headers(auth=True, content_type=None)) as response:
                        if response.status != 200:
                            raw = await response.text()
                            try:
                                body = json.loads(raw)
                            except json.JSONDecodeError:
                                body = {}
                            message, code = _error_message(body, raw[:1000] or response.reason)
                            raise OpenRouterAPIError(message, status=response.status, code=code)
                        content_type = response.headers.get("Content-Type", "video/mp4").split(";", 1)[0]
                        total_header = response.headers.get("Content-Length")
                        total = int(total_header) if total_header and total_header.isdigit() else None
                        if total is not None and total > max_bytes:
                            raise OpenRouterAPIError(f"Video is larger than the {max_bytes} byte safety limit")
                        written = 0
                        with partial.open("wb") as handle:
                            async for chunk in response.content.iter_chunked(1024 * 1024):
                                written += len(chunk)
                                if written > max_bytes:
                                    raise OpenRouterAPIError(
                                        f"Video exceeded the {max_bytes} byte safety limit"
                                    )
                                handle.write(chunk)
                                if progress:
                                    progress(written, total)
                        os.replace(partial, destination)
                        return destination, content_type
            except OpenRouterAPIError as exc:
                last_error = exc
                if exc.status not in {408, 429, 500, 502, 503, 504} or attempt == 2:
                    raise
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                last_error = exc
                if attempt == 2:
                    raise OpenRouterAPIError(f"Could not download completed video: {exc}") from exc
            finally:
                # A retry or ComfyUI interrupt must never leave a misleading partial artifact.
                # On success os.replace() has already removed the .part path.
                if partial.exists():
                    partial.unlink(missing_ok=True)
            await asyncio.sleep(min(10.0, (2**attempt) + random.random()))
        raise OpenRouterAPIError(f"Could not download completed video: {last_error}")


async def await_interruptibly(
    awaitable: Awaitable[T],
    *,
    interrupt_check: Callable[[], None] | None = None,
    interval: float = 0.5,
) -> T:
    task = asyncio.create_task(awaitable)
    try:
        while not task.done():
            done, _ = await asyncio.wait({task}, timeout=max(0.1, interval))
            if done:
                break
            if interrupt_check:
                interrupt_check()
        return await task
    except BaseException:
        if not task.done():
            task.cancel()
            try:
                await task
            except BaseException:
                pass
        raise
