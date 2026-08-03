"""Private, project-local media storage for the OpenRouter Studio interface.

The HTTP layer may expose :func:`public_asset`, but paths returned by
:func:`get_asset` are deliberately for trusted Python callers only.  Stored
filenames are generated here and never derived from browser filenames.
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from .config import data_directory
from .ledger import get_job, utc_now


MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_MASK_BYTES = 16 * 1024 * 1024
MAX_METADATA_BYTES = 16 * 1024
# Asset nodes materialize RGBA, RGB, and MASK arrays at the same time. Keeping
# the decoded ceiling below 24 MP prevents a single browser upload from causing
# multi-gigabyte transient allocations inside ComfyUI while still covering 4K
# square work comfortably.
MAX_IMAGE_PIXELS = 24_000_000
MAX_JOB_ARTIFACT_BYTES = 2 * 1024 * 1024 * 1024

_LOCK = threading.RLock()
_ASSET_ID = re.compile(r"\A[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z")
_KINDS = {
    "image",
    "character",
    "style",
    "product",
    "location",
    "logo",
    "reference",
    "edit",
}
_IMAGE_FORMATS = {
    "PNG": ("image/png", ".png"),
    "JPEG": ("image/jpeg", ".jpg"),
    "WEBP": ("image/webp", ".webp"),
}
_CONTENT_TYPE_ALIASES = {
    "image/jpg": "image/jpeg",
    "image/pjpeg": "image/jpeg",
}
_PUBLIC_METADATA_KEYS = {
    "canvas",
    "edit_operation",
    "favorite",
    "layers",
    "model_id",
    "operations",
    "parent_asset_id",
    "source_asset_id",
    "tags",
    "technique_id",
}
_PRIVATE_METADATA_KEYS = re.compile(
    r"(?:^|[_-])"
    r"(api[_-]?key|authorization|credential|password|path|payload|prompt|request|secret|token)"
    r"(?:$|[_-])",
    re.IGNORECASE,
)
_SECRET_VALUE = re.compile(r"(?i)(?:\bsk-or-v1-[A-Za-z0-9_-]+|\bbearer\s+\S+)")
_WINDOWS_ABSOLUTE = re.compile(r"\A[A-Za-z]:[\\/]")

_ARTIFACT_TYPES = {
    ".png": ("image/png", False),
    ".jpg": ("image/jpeg", False),
    ".jpeg": ("image/jpeg", False),
    ".webp": ("image/webp", False),
    ".svg": ("image/svg+xml", True),
    ".mp4": ("video/mp4", False),
    ".webm": ("video/webm", False),
    ".mov": ("video/quicktime", False),
    ".mpeg": ("video/mpeg", False),
    ".mpg": ("video/mpeg", False),
}


class AssetStoreError(RuntimeError):
    """Base class for expected local asset-store errors."""


class AssetValidationError(AssetStoreError, ValueError):
    """Raised when an asset request fails validation."""


class AssetNotFoundError(AssetStoreError, LookupError):
    """Raised when an asset or requested asset part does not exist."""


def assets_directory() -> Path:
    root = data_directory() / "studio_assets"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        root.chmod(0o700)
    return root


def assets_database_path() -> Path:
    return data_directory() / "studio_assets.sqlite3"


def job_output_directory() -> Path:
    """Return the same owned output root used by ``media.output_directory``.

    This small local definition keeps HTTP route imports independent from the
    heavier tensor/video modules that ComfyUI loads for generation nodes.
    """

    try:
        import folder_paths  # type: ignore

        root = Path(folder_paths.get_output_directory()) / "openrouter_studio"
    except Exception:
        root = data_directory() / "outputs"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _connect() -> sqlite3.Connection:
    path = assets_database_path()
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS studio_assets (
            asset_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            image_filename TEXT NOT NULL,
            image_media_type TEXT NOT NULL,
            image_bytes INTEGER NOT NULL,
            width INTEGER NOT NULL,
            height INTEGER NOT NULL,
            mask_filename TEXT,
            mask_media_type TEXT,
            mask_bytes INTEGER,
            source_job_id TEXT,
            metadata TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS studio_assets_updated_at "
        "ON studio_assets(updated_at DESC)"
    )
    connection.commit()
    if path.exists() and os.name != "nt":
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return connection


def _is_relative_to(candidate: Path, root: Path) -> bool:
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return candidate != root


def _owned_path(path: Path, root: Path, *, require_exists: bool = True) -> Path:
    try:
        resolved_root = root.resolve(strict=True)
        resolved = path.resolve(strict=require_exists)
    except OSError as exc:
        raise AssetNotFoundError("Stored media is unavailable") from exc
    if not _is_relative_to(resolved, resolved_root):
        raise AssetValidationError("Stored media path is outside its owned directory")
    return resolved


def _normalize_asset_id(value: str) -> str:
    candidate = str(value or "").strip().lower()
    if not _ASSET_ID.fullmatch(candidate):
        raise AssetValidationError("Invalid Studio asset identifier")
    return candidate


def _clean_name(value: str | None) -> str:
    name = str(value or "Untitled asset").replace("\x00", "").strip()
    name = " ".join(name.split())
    if not name:
        name = "Untitled asset"
    if len(name) > 120:
        raise AssetValidationError("Asset name must be 120 characters or fewer")
    return name


def _clean_kind(value: str | None) -> str:
    kind = str(value or "image").strip().lower()
    if kind not in _KINDS:
        raise AssetValidationError(
            "Asset kind must be image, character, style, product, location, logo, "
            "reference, or edit"
        )
    return kind


def _metadata_value(value: Any, *, depth: int = 0) -> Any:
    if depth > 6:
        raise AssetValidationError("Asset metadata is nested too deeply")
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise AssetValidationError("Asset metadata numbers must be finite")
        return value
    if isinstance(value, str):
        if len(value) > 1_000:
            raise AssetValidationError("Asset metadata strings must be 1000 characters or fewer")
        if "\x00" in value or _SECRET_VALUE.search(value):
            raise AssetValidationError("Asset metadata cannot contain credentials")
        if value.startswith(("/", "~/")) or _WINDOWS_ABSOLUTE.match(value):
            raise AssetValidationError("Asset metadata cannot contain absolute paths")
        return value
    if isinstance(value, list):
        if len(value) > 100:
            raise AssetValidationError("Asset metadata lists may contain at most 100 items")
        return [_metadata_value(item, depth=depth + 1) for item in value]
    if isinstance(value, dict):
        if len(value) > 100:
            raise AssetValidationError("Asset metadata objects may contain at most 100 fields")
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key or len(key) > 80:
                raise AssetValidationError("Asset metadata field names must be short strings")
            if _PRIVATE_METADATA_KEYS.search(key):
                raise AssetValidationError("Asset metadata cannot contain private request fields")
            result[key] = _metadata_value(item, depth=depth + 1)
        return result
    raise AssetValidationError("Asset metadata must contain only JSON-compatible values")


def _clean_metadata(value: dict[str, Any] | None) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise AssetValidationError("Asset metadata must be a JSON object")
    cleaned = _metadata_value(value)
    encoded = json.dumps(
        cleaned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    if len(encoded.encode("utf-8")) > MAX_METADATA_BYTES:
        raise AssetValidationError("Asset metadata is too large")
    return cleaned


def _inspect_image(
    raw: bytes,
    *,
    advertised_media_type: str | None,
    maximum_bytes: int,
    label: str,
) -> tuple[str, str, int, int]:
    if not raw:
        raise AssetValidationError(f"{label} is empty")
    if len(raw) > maximum_bytes:
        raise AssetValidationError(f"{label} exceeds its byte limit")
    try:
        with Image.open(io.BytesIO(raw)) as source:
            image_format = str(source.format or "").upper()
            width, height = source.size
            frames = int(getattr(source, "n_frames", 1))
            if image_format not in _IMAGE_FORMATS:
                raise AssetValidationError(f"{label} must be PNG, JPEG, or WebP")
            if frames != 1:
                raise AssetValidationError(f"{label} must contain exactly one frame")
            # Reject oversized images from their header before Pillow allocates
            # a decoded pixel buffer. EXIF orientation can swap dimensions but
            # never changes their product.
            if width < 1 or height < 1 or width * height > MAX_IMAGE_PIXELS:
                raise AssetValidationError(
                    f"{label} exceeds the 24 megapixel safety limit"
                )
            source.verify()
        # Pillow's verify() checks container structure but may accept a
        # truncated JPEG that fails only when pixels are decoded. Reopen and
        # force a complete decode before anything is persisted.
        with Image.open(io.BytesIO(raw)) as decoded:
            decoded.load()
            # Browser canvases and the Comfy node both operate on the displayed
            # orientation. Persist that orientation's dimensions so a rotated
            # JPEG cannot make its public metadata disagree with its tensor or
            # silently stretch an editor mask.
            width, height = ImageOps.exif_transpose(decoded).size
    except AssetValidationError:
        raise
    except Exception as exc:
        raise AssetValidationError(f"{label} is not a valid supported image") from exc
    if width < 1 or height < 1 or width * height > MAX_IMAGE_PIXELS:
        raise AssetValidationError(f"{label} exceeds the 24 megapixel safety limit")
    media_type, extension = _IMAGE_FORMATS[image_format]
    advertised = str(advertised_media_type or "").split(";", 1)[0].strip().lower()
    advertised = _CONTENT_TYPE_ALIASES.get(advertised, advertised)
    if advertised and advertised not in {"application/octet-stream", media_type}:
        raise AssetValidationError(f"{label} content type does not match its bytes")
    return media_type, extension, width, height


def _atomic_write(directory: Path, filename: str, raw: bytes) -> Path:
    target = directory / filename
    descriptor, temp_name = tempfile.mkstemp(prefix=".asset-", suffix=".tmp", dir=directory)
    temporary = Path(temp_name)
    try:
        if os.name != "nt":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        if os.name != "nt":
            target.chmod(0o600)
    finally:
        if temporary.exists():
            temporary.unlink()
    return target


def _normalize_source_job(identifier: str | None) -> str | None:
    if identifier is None or not str(identifier).strip():
        return None
    candidate = str(identifier).strip()
    if len(candidate) > 512:
        raise AssetValidationError("Source job identifier is too long")
    job = get_job(candidate)
    if job is None:
        raise AssetValidationError("Source job was not found")
    local_id = str(job.get("local_job_id") or "").strip()
    if not local_id:
        raise AssetValidationError("Source job has no local identifier")
    return local_id


def _record(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    asset_id = _normalize_asset_id(str(item.get("asset_id") or ""))
    directory = assets_directory() / asset_id
    if directory.is_symlink():
        raise AssetValidationError("Stored asset directory cannot be a symbolic link")
    image_filename = Path(str(item.get("image_filename") or "")).name
    if not image_filename or image_filename != item.get("image_filename"):
        raise AssetValidationError("Stored asset filename is invalid")
    image_entry = directory / image_filename
    if image_entry.is_symlink():
        raise AssetValidationError("Stored asset media cannot be a symbolic link")
    image_path = _owned_path(image_entry, assets_directory())
    mask_path: Path | None = None
    if item.get("mask_filename"):
        mask_filename = Path(str(item["mask_filename"])).name
        if mask_filename != item["mask_filename"]:
            raise AssetValidationError("Stored mask filename is invalid")
        mask_entry = directory / mask_filename
        if mask_entry.is_symlink():
            raise AssetValidationError("Stored asset media cannot be a symbolic link")
        mask_path = _owned_path(mask_entry, assets_directory())
    try:
        metadata = json.loads(str(item.get("metadata") or "{}"))
    except json.JSONDecodeError:
        metadata = {}
    item["metadata"] = metadata if isinstance(metadata, dict) else {}
    item["image_path"] = image_path
    item["mask_path"] = mask_path
    return item


def create_asset(
    *,
    image: bytes,
    image_media_type: str | None = None,
    mask: bytes | None = None,
    mask_media_type: str | None = None,
    name: str | None = None,
    kind: str | None = None,
    source_job_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create an asset atomically and return its trusted internal record."""

    image_type, image_extension, width, height = _inspect_image(
        image,
        advertised_media_type=image_media_type,
        maximum_bytes=MAX_IMAGE_BYTES,
        label="Image",
    )
    mask_details: tuple[str, str, int, int] | None = None
    if mask is not None:
        mask_details = _inspect_image(
            mask,
            advertised_media_type=mask_media_type,
            maximum_bytes=MAX_MASK_BYTES,
            label="Mask",
        )
        if mask_details[2:] != (width, height):
            raise AssetValidationError("Mask dimensions must match the image dimensions")

    clean_name = _clean_name(name)
    clean_kind = _clean_kind(kind)
    clean_metadata = _clean_metadata(metadata)
    clean_source_job = _normalize_source_job(source_job_id)
    asset_id = str(uuid.uuid4())
    now = utc_now()
    image_filename = f"image{image_extension}"
    mask_filename = f"mask{mask_details[1]}" if mask_details else None
    directory = assets_directory() / asset_id

    with _LOCK:
        directory.mkdir(mode=0o700)
        try:
            _atomic_write(directory, image_filename, image)
            if mask is not None and mask_filename is not None:
                _atomic_write(directory, mask_filename, mask)
            with closing(_connect()) as connection:
                connection.execute(
                    """
                    INSERT INTO studio_assets (
                        asset_id, name, kind, created_at, updated_at,
                        image_filename, image_media_type, image_bytes, width, height,
                        mask_filename, mask_media_type, mask_bytes, source_job_id, metadata
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        asset_id,
                        clean_name,
                        clean_kind,
                        now,
                        now,
                        image_filename,
                        image_type,
                        len(image),
                        width,
                        height,
                        mask_filename,
                        mask_details[0] if mask_details else None,
                        len(mask) if mask is not None else None,
                        clean_source_job,
                        json.dumps(
                            clean_metadata,
                            sort_keys=True,
                            separators=(",", ":"),
                            allow_nan=False,
                        ),
                    ),
                )
                connection.commit()
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise
    created = get_asset(asset_id)
    if created is None:  # pragma: no cover - defensive guard around committed storage.
        raise AssetStoreError("Created asset could not be read back")
    return created


def get_asset(asset_id: str) -> dict[str, Any] | None:
    """Return trusted metadata, including absolute image/mask paths, to Python code."""

    normalized = _normalize_asset_id(asset_id)
    with _LOCK, closing(_connect()) as connection:
        row = connection.execute(
            "SELECT * FROM studio_assets WHERE asset_id = ?", (normalized,)
        ).fetchone()
    return _record(row) if row is not None else None


def list_assets(limit: int = 50) -> list[dict[str, Any]]:
    bounded = max(1, min(int(limit), 100))
    results: list[dict[str, Any]] = []
    offset = 0
    page_size = max(25, bounded)
    # Apply the public limit to valid assets, not raw rows. A few manually
    # removed newest files must not hide older usable library entries.
    while len(results) < bounded:
        with _LOCK, closing(_connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM studio_assets ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                (page_size, offset),
            ).fetchall()
        if not rows:
            break
        for row in rows:
            try:
                results.append(_record(row))
            except (AssetNotFoundError, AssetValidationError, OSError):
                # Its database row remains directly deletable by id.
                continue
            if len(results) >= bounded:
                break
        offset += len(rows)
        if len(rows) < page_size:
            break
    return results


def asset_media_path(asset_id: str, part: str = "image") -> Path | None:
    """Resolve a validated asset image or mask path for trusted local consumers."""

    if part not in {"image", "mask"}:
        raise AssetValidationError("Asset part must be image or mask")
    asset = get_asset(asset_id)
    if asset is None:
        raise AssetNotFoundError("Studio asset was not found")
    path = asset.get(f"{part}_path")
    if not isinstance(path, Path):
        if part == "mask":
            return None
        raise AssetNotFoundError(f"Studio asset has no {part}")
    maximum = MAX_IMAGE_BYTES if part == "image" else MAX_MASK_BYTES
    details = path.stat()
    if not path.is_file() or path.is_symlink() or details.st_size > maximum:
        raise AssetValidationError("Stored asset media failed its safety check")
    return _owned_path(path, assets_directory())


def load_asset_image(asset_id: str) -> Image.Image:
    path = asset_media_path(asset_id, "image")
    if path is None:  # pragma: no cover - image is mandatory in valid records.
        raise AssetNotFoundError("Studio asset has no image")
    with Image.open(path) as source:
        return ImageOps.exif_transpose(source).convert("RGBA").copy()


def load_asset_mask(asset_id: str) -> Image.Image | None:
    asset = get_asset(asset_id)
    if asset is None:
        raise AssetNotFoundError("Studio asset was not found")
    if asset.get("mask_path") is None:
        return None
    path = asset_media_path(asset_id, "mask")
    if path is None:  # pragma: no cover - checked from the same locked record.
        return None
    with Image.open(path) as source:
        rgba = ImageOps.exif_transpose(source).convert("RGBA")
        # Canvas masks are transparent except where the user paints. Pillow's
        # direct RGBA -> L conversion ignores alpha and would turn transparent
        # white pixels into a fully selected mask. Composite onto black first
        # so transparency means "not masked", matching Comfy MASK semantics.
        black = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
        return Image.alpha_composite(black, rgba).convert("L").copy()


def public_asset(asset: dict[str, Any]) -> dict[str, Any]:
    """Project an internal record without paths or free-form private metadata."""

    asset_id = _normalize_asset_id(str(asset.get("asset_id") or ""))
    metadata = asset.get("metadata")
    safe_metadata = {
        key: value
        for key, value in (metadata.items() if isinstance(metadata, dict) else ())
        if key in _PUBLIC_METADATA_KEYS
    }
    image = {
        "url": f"/openrouter_studio/assets/{asset_id}/image",
        "media_type": asset.get("image_media_type"),
        "bytes": asset.get("image_bytes"),
        "width": asset.get("width"),
        "height": asset.get("height"),
    }
    mask = None
    if asset.get("mask_filename"):
        mask = {
            "url": f"/openrouter_studio/assets/{asset_id}/mask",
            "media_type": asset.get("mask_media_type"),
            "bytes": asset.get("mask_bytes"),
        }
    return {
        "asset_id": asset_id,
        "name": asset.get("name"),
        "kind": asset.get("kind"),
        "created_at": asset.get("created_at"),
        "updated_at": asset.get("updated_at"),
        "source_job_id": asset.get("source_job_id"),
        "image": image,
        "mask": mask,
        "metadata": safe_metadata,
    }


def delete_asset(asset_id: str) -> bool:
    normalized = _normalize_asset_id(asset_id)
    with _LOCK:
        with closing(_connect()) as connection:
            row = connection.execute(
                "SELECT asset_id FROM studio_assets WHERE asset_id = ?", (normalized,)
            ).fetchone()
        if row is None:
            return False

        root = assets_directory().resolve(strict=True)
        directory = root / normalized
        trash = root / f".delete-{normalized}-{uuid.uuid4().hex}"
        moved = False
        # The asset id is a validated UUID and therefore cannot escape root.
        # Rename the directory entry itself (including a malicious symlink)
        # without resolving or traversing it, so stale/corrupt rows remain
        # recoverably deletable.
        if directory.exists() or directory.is_symlink():
            os.replace(directory, trash)
            moved = True
        try:
            with closing(_connect()) as connection:
                connection.execute("DELETE FROM studio_assets WHERE asset_id = ?", (normalized,))
                connection.commit()
        except Exception:
            if moved:
                os.replace(trash, directory)
            raise
        if moved:
            try:
                if trash.is_symlink() or not trash.is_dir():
                    trash.unlink(missing_ok=True)
                else:
                    shutil.rmtree(trash)
            except OSError:
                # The database deletion already committed. Keep a quarantined,
                # hidden directory for later manual cleanup rather than report
                # a false deletion failure to the browser.
                pass
    return True


def completed_job_artifact(
    identifier: str,
    *,
    maximum_bytes: int = MAX_JOB_ARTIFACT_BYTES,
) -> tuple[Path, str, bool, dict[str, Any]]:
    """Resolve a completed job artifact below OpenRouter Studio's output directory.

    Returns ``(path, media_type, force_download, job)``.  The raw ledger row is
    for trusted callers and must never be serialized directly.
    """

    candidate = str(identifier or "").strip()
    if not candidate or len(candidate) > 512:
        raise AssetValidationError("Invalid job identifier")
    job = get_job(candidate)
    if job is None:
        raise AssetNotFoundError("Job was not found")
    if str(job.get("status") or "").lower() != "completed":
        raise AssetValidationError("Job artifact is available only after completion")
    raw_path = str(job.get("output_path") or "").strip()
    if not raw_path:
        raise AssetNotFoundError("Completed job has no stored artifact")
    raw_candidate = Path(raw_path)
    if raw_candidate.is_symlink():
        raise AssetValidationError("Job artifact cannot be a symbolic link")
    root = job_output_directory()
    path = _owned_path(raw_candidate, root)
    if not path.is_file():
        raise AssetNotFoundError("Job artifact is unavailable")
    size = path.stat().st_size
    if size < 1 or size > maximum_bytes:
        raise AssetValidationError("Job artifact exceeds the serving size limit")
    descriptor = _ARTIFACT_TYPES.get(path.suffix.lower())
    if descriptor is None:
        raise AssetValidationError("Job artifact type is not safe to serve")
    media_type, force_download = descriptor
    ledger_media = str(job.get("media_type") or "").lower()
    if ledger_media in {"image", "video"} and not media_type.startswith(f"{ledger_media}/"):
        raise AssetValidationError("Job artifact type does not match the ledger")
    return path, media_type, force_download, job


def create_asset_from_job(
    source_job_id: str,
    *,
    name: str | None = None,
    kind: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    path, media_type, force_download, job = completed_job_artifact(
        source_job_id,
        maximum_bytes=MAX_IMAGE_BYTES,
    )
    if force_download or not media_type.startswith("image/"):
        raise AssetValidationError("Only PNG, JPEG, or WebP image jobs can become Studio assets")
    return create_asset(
        image=path.read_bytes(),
        image_media_type=media_type,
        name=name,
        kind=kind,
        source_job_id=str(job.get("local_job_id") or source_job_id),
        metadata=metadata,
    )


__all__ = [
    "AssetNotFoundError",
    "AssetStoreError",
    "AssetValidationError",
    "MAX_IMAGE_BYTES",
    "MAX_JOB_ARTIFACT_BYTES",
    "MAX_MASK_BYTES",
    "MAX_METADATA_BYTES",
    "asset_media_path",
    "assets_database_path",
    "assets_directory",
    "completed_job_artifact",
    "create_asset",
    "create_asset_from_job",
    "delete_asset",
    "get_asset",
    "job_output_directory",
    "list_assets",
    "load_asset_image",
    "load_asset_mask",
    "public_asset",
]
