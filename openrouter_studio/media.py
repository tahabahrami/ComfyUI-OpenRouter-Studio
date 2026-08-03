from __future__ import annotations

import base64
import binascii
import io
import json
import re
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import torch
from PIL import Image, ImageOps


def output_directory() -> Path:
    try:
        import folder_paths  # type: ignore

        root = Path(folder_paths.get_output_directory()) / "openrouter_studio"
    except Exception:
        from .config import data_directory

        root = data_directory() / "outputs"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-.")
    return cleaned[:80] or "openrouter"


def unique_output_stem(model_id: str, suffix: str = "") -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    token = uuid.uuid4().hex[:8]
    extra = f"-{_slug(suffix)}" if suffix else ""
    return f"{timestamp}-{_slug(model_id)}{extra}-{token}"


def iter_tensor_images(values: Iterable[torch.Tensor]) -> Iterable[torch.Tensor]:
    for tensor in values:
        if tensor is None:
            continue
        if tensor.ndim == 3:
            yield tensor
        elif tensor.ndim == 4:
            for index in range(tensor.shape[0]):
                yield tensor[index]
        else:
            raise ValueError(f"Expected IMAGE tensor with 3 or 4 dimensions, got {tuple(tensor.shape)}")


def image_tensor_to_png_bytes(tensor: torch.Tensor, *, max_megapixels: float = 32.0) -> bytes:
    image = tensor.detach().cpu().float().clamp(0, 1)
    if image.ndim == 4:
        image = image[0]
    if image.ndim != 3 or image.shape[-1] not in {1, 3, 4}:
        raise ValueError(f"Unsupported IMAGE tensor shape: {tuple(image.shape)}")
    array = (image.numpy() * 255.0).round().astype(np.uint8)
    if array.shape[-1] == 1:
        array = np.repeat(array, 3, axis=-1)
    mode = "RGBA" if array.shape[-1] == 4 else "RGB"
    pil = Image.fromarray(array, mode=mode)
    max_pixels = int(max_megapixels * 1_000_000)
    if pil.width * pil.height > max_pixels:
        scale = (max_pixels / (pil.width * pil.height)) ** 0.5
        pil = pil.resize(
            (max(1, round(pil.width * scale)), max(1, round(pil.height * scale))),
            Image.Resampling.LANCZOS,
        )
    buffer = io.BytesIO()
    pil.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def image_tensors_to_data_urls(
    tensors: Iterable[torch.Tensor], *, max_megapixels: float = 32.0
) -> list[str]:
    urls: list[str] = []
    for image in iter_tensor_images(tensors):
        raw = image_tensor_to_png_bytes(image, max_megapixels=max_megapixels)
        urls.append("data:image/png;base64," + base64.b64encode(raw).decode("ascii"))
    return urls


def audio_to_wav_data_url(audio: dict[str, Any], *, max_bytes: int = 64 * 1024 * 1024) -> str:
    waveform = audio.get("waveform")
    sample_rate = int(audio.get("sample_rate", 0))
    if not isinstance(waveform, torch.Tensor) or sample_rate <= 0:
        raise ValueError("Invalid ComfyUI AUDIO input")
    samples = waveform.detach().cpu().float()
    if samples.ndim == 3:
        samples = samples[0]
    if samples.ndim == 1:
        samples = samples.unsqueeze(0)
    if samples.ndim != 2:
        raise ValueError(f"Unsupported AUDIO waveform shape: {tuple(samples.shape)}")
    channels = int(samples.shape[0])
    pcm = (samples.clamp(-1, 1).transpose(0, 1).numpy() * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes(pcm.tobytes())
    raw = buffer.getvalue()
    if len(raw) > max_bytes:
        raise ValueError(f"Audio reference exceeds the {max_bytes} byte safety limit")
    return "data:audio/wav;base64," + base64.b64encode(raw).decode("ascii")


def video_to_mp4_data_url(video: Any, *, max_bytes: int = 150 * 1024 * 1024) -> str:
    from comfy_api.latest import Types

    buffer = io.BytesIO()
    video.save_to(buffer, format=Types.VideoContainer.MP4, codec=Types.VideoCodec.H264)
    raw = buffer.getvalue()
    if len(raw) > max_bytes:
        raise ValueError(f"Video reference exceeds the {max_bytes} byte safety limit")
    return "data:video/mp4;base64," + base64.b64encode(raw).decode("ascii")


def _detect_media_type(raw: bytes, advertised: str | None) -> str:
    if advertised:
        return advertised.split(";", 1)[0].strip().lower()
    head = raw[:256].lstrip().lower()
    if head.startswith(b"<svg") or b"<svg" in head:
        return "image/svg+xml"
    if raw.startswith(b"\x89PNG"):
        return "image/png"
    if raw.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


def _extension_for_media_type(media_type: str) -> str:
    return {
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/webp": ".webp",
        "image/svg+xml": ".svg",
        "video/mp4": ".mp4",
        "video/webm": ".webm",
        "video/quicktime": ".mov",
        "video/mpeg": ".mpeg",
    }.get(media_type, ".bin")


def decode_image_response(
    response: dict[str, Any],
    *,
    model_id: str,
    save_raw: bool = True,
    max_output_megapixels: float = 80.0,
) -> tuple[torch.Tensor, torch.Tensor, list[str], list[dict[str, Any]]]:
    items = response.get("data")
    if not isinstance(items, list) or not items:
        raise ValueError("OpenRouter image response did not contain data[]")
    decoded: list[Image.Image] = []
    artifact_paths: list[str] = []
    details: list[dict[str, Any]] = []
    stem = unique_output_stem(model_id)
    root = output_directory()

    for index, item in enumerate(items):
        if not isinstance(item, dict) or not item.get("b64_json"):
            raise ValueError(f"OpenRouter image response item {index} is missing b64_json")
        try:
            raw = base64.b64decode(str(item["b64_json"]), validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError(f"Image {index} contains invalid base64 data") from exc
        media_type = _detect_media_type(raw, item.get("media_type"))
        extension = _extension_for_media_type(media_type)
        raw_path = root / f"{stem}-{index + 1}{extension}"
        if save_raw or media_type == "image/svg+xml":
            raw_path.write_bytes(raw)
            artifact_paths.append(str(raw_path))

        raster = raw
        if media_type == "image/svg+xml":
            try:
                import resvg_py
            except ImportError as exc:
                raise RuntimeError(
                    f"Vector result saved to {raw_path}, but resvg-py is not installed for preview rasterization"
                ) from exc
            try:
                raster = resvg_py.svg_to_bytes(svg_string=raw.decode("utf-8"))
            except Exception as exc:
                raise RuntimeError(
                    f"Vector result was preserved at {raw_path}, but its SVG preview could not be rendered: {exc}"
                ) from exc
        try:
            with Image.open(io.BytesIO(raster)) as source:
                image = ImageOps.exif_transpose(source).convert("RGBA")
        except Exception as exc:
            raise ValueError(f"Could not decode generated image {index}: {exc}") from exc
        if image.width * image.height > int(max_output_megapixels * 1_000_000):
            raise ValueError(
                f"Generated image {index} exceeds the {max_output_megapixels:g} MP safety limit"
            )
        decoded.append(image.copy())
        details.append(
            {
                "index": index,
                "media_type": media_type,
                "width": image.width,
                "height": image.height,
                "artifact_path": str(raw_path) if raw_path.exists() else None,
            }
        )

    max_width = max(image.width for image in decoded)
    max_height = max(image.height for image in decoded)
    images: list[torch.Tensor] = []
    masks: list[torch.Tensor] = []
    for image in decoded:
        canvas = Image.new("RGBA", (max_width, max_height), (0, 0, 0, 0))
        canvas.paste(image, (0, 0))
        array = np.asarray(canvas, dtype=np.float32) / 255.0
        images.append(torch.from_numpy(array[..., :3].copy()))
        masks.append(torch.from_numpy((1.0 - array[..., 3]).copy()))
    return torch.stack(images), torch.stack(masks), artifact_paths, details


def video_extension(content_type: str) -> str:
    return _extension_for_media_type(content_type.split(";", 1)[0].strip().lower())


def video_poster(path: Path) -> torch.Tensor:
    import av

    with av.open(str(path), mode="r") as container:
        stream = container.streams.video[0]
        frame = next(container.decode(stream), None)
        if frame is None:
            raise ValueError("Completed video contains no decodable frames")
        array = frame.to_ndarray(format="rgb24").astype(np.float32) / 255.0
    return torch.from_numpy(array).unsqueeze(0)


def artifacts_json(paths: list[str]) -> str:
    return json.dumps(paths, indent=2)
