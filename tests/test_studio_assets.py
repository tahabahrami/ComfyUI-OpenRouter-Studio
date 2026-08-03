from __future__ import annotations

import io
import json
import os
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from openrouter_studio import ledger, routes, studio_assets


def png_bytes(size: tuple[int, int] = (8, 6), *, mode: str = "RGBA") -> bytes:
    color = (30, 80, 140, 255) if mode == "RGBA" else 180
    image = Image.new(mode, size, color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def jpeg_bytes(size: tuple[int, int] = (8, 6)) -> bytes:
    image = Image.new("RGB", size, (30, 80, 140))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def oriented_jpeg_bytes(
    size: tuple[int, int] = (2, 3), *, orientation: int = 6
) -> bytes:
    image = Image.new("RGB", size, (30, 80, 140))
    exif = Image.Exif()
    exif[274] = orientation
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90, exif=exif)
    return buffer.getvalue()


def transparent_white_mask_bytes(size: tuple[int, int] = (3, 2)) -> bytes:
    image = Image.new("RGBA", size, (255, 255, 255, 0))
    image.putpixel((1, 0), (255, 255, 255, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def oversized_png_header() -> bytes:
    raw = bytearray(png_bytes((1, 1)))
    raw[16:20] = struct.pack(">I", 5_000)
    raw[20:24] = struct.pack(">I", 5_000)
    raw[29:33] = struct.pack(">I", zlib.crc32(raw[12:29]) & 0xFFFFFFFF)
    return bytes(raw)


class BodyStream:
    def __init__(self, body: bytes) -> None:
        self.body = body

    async def iter_chunked(self, size: int):
        for offset in range(0, len(self.body), size):
            yield self.body[offset : offset + size]


class StudioRequest:
    def __init__(
        self,
        body: bytes = b"",
        *,
        query: dict[str, str] | None = None,
        match_info: dict[str, str] | None = None,
        content_type: str = "application/json",
        remote: str = "127.0.0.1",
        host: str = "127.0.0.1:8188",
        origin: str | None = None,
        fetch_site: str = "same-origin",
        mutation_header: bool = False,
    ) -> None:
        self.query = query or {}
        self.match_info = match_info or {}
        self.remote = remote
        self.scheme = "http"
        self.content_type = content_type
        self.content_length = len(body)
        self.content = BodyStream(body)
        self.headers = {
            "Host": host,
            "Content-Type": content_type,
            "Sec-Fetch-Site": fetch_site,
        }
        if origin is not None:
            self.headers["Origin"] = origin
        if mutation_header:
            self.headers["X-OpenRouter-Studio-Asset"] = "1"


def response_json(response: web.Response) -> dict:
    return json.loads(response.text)


class IsolatedAssetStoreTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.environment = patch.dict(
            os.environ,
            {"OPENROUTER_STUDIO_DATA_DIR": self.temp_dir.name},
            clear=True,
        )
        self.environment.start()

    def tearDown(self) -> None:
        self.environment.stop()
        self.temp_dir.cleanup()


class StudioAssetStoreTests(IsolatedAssetStoreTestCase):
    def test_create_list_load_project_and_delete_asset(self) -> None:
        created = studio_assets.create_asset(
            image=png_bytes(),
            image_media_type="image/png",
            mask=png_bytes(mode="L"),
            mask_media_type="image/png",
            name="  Product   hero  ",
            kind="product",
            metadata={
                "favorite": True,
                "tags": ["hero", "approved"],
                "operations": ["crop", "mask"],
                "canvas": {"width": 8, "height": 6},
                "layers": [{"name": "Base", "x": 0, "y": 0}],
                "editor_note": "private local note",
            },
        )

        self.assertEqual(created["name"], "Product hero")
        self.assertTrue(created["image_path"].is_absolute())
        self.assertTrue(created["mask_path"].is_absolute())
        self.assertEqual(studio_assets.load_asset_image(created["asset_id"]).size, (8, 6))
        self.assertEqual(studio_assets.load_asset_mask(created["asset_id"]).size, (8, 6))
        self.assertEqual(len(studio_assets.list_assets()), 1)

        public = studio_assets.public_asset(created)
        encoded = json.dumps(public)
        self.assertNotIn(self.temp_dir.name, encoded)
        self.assertNotIn("image_path", encoded)
        self.assertNotIn("editor_note", encoded)
        self.assertEqual(
            public["metadata"],
            {
                "canvas": {"width": 8, "height": 6},
                "favorite": True,
                "layers": [{"name": "Base", "x": 0, "y": 0}],
                "operations": ["crop", "mask"],
                "tags": ["hero", "approved"],
            },
        )
        self.assertEqual(public["image"]["width"], 8)
        self.assertTrue(public["mask"]["url"].endswith("/mask"))

        self.assertTrue(studio_assets.delete_asset(created["asset_id"]))
        self.assertIsNone(studio_assets.get_asset(created["asset_id"]))
        self.assertFalse(studio_assets.delete_asset(created["asset_id"]))

    def test_rejects_mismatched_mask_and_private_metadata(self) -> None:
        with self.assertRaisesRegex(studio_assets.AssetValidationError, "Mask dimensions"):
            studio_assets.create_asset(
                image=png_bytes((8, 6)),
                mask=png_bytes((4, 4), mode="L"),
            )
        with self.assertRaisesRegex(studio_assets.AssetValidationError, "private request"):
            studio_assets.create_asset(
                image=png_bytes(),
                metadata={"prompt": "do not store me"},
            )
        with self.assertRaisesRegex(studio_assets.AssetValidationError, "absolute paths"):
            studio_assets.create_asset(
                image=png_bytes(),
                metadata={"note": "/private/output.png"},
            )
        with self.assertRaisesRegex(studio_assets.AssetValidationError, "finite"):
            studio_assets.create_asset(
                image=png_bytes(),
                metadata={"favorite": float("nan")},
            )
        with self.assertRaisesRegex(studio_assets.AssetValidationError, "valid supported image"):
            studio_assets.create_asset(
                image=jpeg_bytes()[:-12],
                image_media_type="image/jpeg",
            )
        with self.assertRaisesRegex(studio_assets.AssetValidationError, "24 megapixel"):
            studio_assets.create_asset(
                image=oversized_png_header(),
                image_media_type="image/png",
            )
        self.assertEqual(studio_assets.list_assets(), [])

    def test_stale_asset_does_not_break_listing_and_remains_deletable(self) -> None:
        valid = studio_assets.create_asset(image=png_bytes(), name="Older valid asset")
        created = studio_assets.create_asset(image=png_bytes(), name="Newer stale asset")
        created["image_path"].unlink()

        listed = studio_assets.list_assets(limit=1)
        self.assertEqual([item["asset_id"] for item in listed], [valid["asset_id"]])
        self.assertTrue(studio_assets.delete_asset(created["asset_id"]))
        self.assertIsNone(studio_assets.get_asset(created["asset_id"]))

    def test_display_orientation_controls_dimensions_and_mask_alignment(self) -> None:
        with self.assertRaisesRegex(studio_assets.AssetValidationError, "Mask dimensions"):
            studio_assets.create_asset(
                image=oriented_jpeg_bytes((2, 3), orientation=6),
                image_media_type="image/jpeg",
                mask=png_bytes((2, 3), mode="L"),
            )

        created = studio_assets.create_asset(
            image=oriented_jpeg_bytes((2, 3), orientation=6),
            image_media_type="image/jpeg",
            mask=transparent_white_mask_bytes((3, 2)),
            mask_media_type="image/png",
        )

        self.assertEqual((created["width"], created["height"]), (3, 2))
        self.assertEqual(studio_assets.load_asset_image(created["asset_id"]).size, (3, 2))
        mask = studio_assets.load_asset_mask(created["asset_id"])
        assert mask is not None
        self.assertEqual(mask.size, (3, 2))
        self.assertEqual(mask.getpixel((0, 0)), 0)
        self.assertEqual(mask.getpixel((1, 0)), 255)

    def test_completed_job_artifact_is_contained_and_importable(self) -> None:
        local_id = ledger.create_job(
            media_type="image",
            model_id="test/image",
            prompt="private prompt",
            request_summary={"prompt": {"sha256": "redacted"}},
            request_fingerprint={"test": True},
        )
        output = studio_assets.job_output_directory() / "result.png"
        output.write_bytes(png_bytes((10, 7)))
        ledger.update_job(local_id, status="completed", output_path=str(output))

        path, media_type, force_download, job = studio_assets.completed_job_artifact(local_id)
        self.assertEqual(path, output.resolve())
        self.assertEqual(media_type, "image/png")
        self.assertFalse(force_download)
        self.assertEqual(job["local_job_id"], local_id)

        asset = studio_assets.create_asset_from_job(local_id, name="Saved result")
        self.assertEqual(asset["source_job_id"], local_id)
        self.assertEqual(asset["width"], 10)
        self.assertNotIn("private prompt", json.dumps(studio_assets.public_asset(asset)))

        outside = Path(self.temp_dir.name).parent / "outside-openrouter-result.png"
        outside.write_bytes(png_bytes())
        try:
            ledger.update_job(local_id, output_path=str(outside))
            with self.assertRaisesRegex(
                studio_assets.AssetValidationError, "outside its owned directory"
            ):
                studio_assets.completed_job_artifact(local_id)
        finally:
            outside.unlink(missing_ok=True)


class StudioAssetRouteTests(IsolatedAssetStoreTestCase, unittest.IsolatedAsyncioTestCase):
    async def test_real_multipart_edit_round_trip_and_parser_limits(self) -> None:
        application = web.Application()
        application.router.add_post("/assets", routes.create_asset_handler)
        application.router.add_get(
            "/assets/{asset_id}/{part}", routes.get_asset_media_handler
        )
        application.router.add_delete(
            "/assets/{asset_id}", routes.delete_asset_handler
        )

        async with TestClient(TestServer(application)) as client:
            base = client.make_url("/")
            origin = f"{base.scheme}://{base.host}:{base.port}"
            mutation_headers = {
                "Origin": origin,
                "Sec-Fetch-Site": "same-origin",
                "X-OpenRouter-Studio-Asset": "1",
            }
            form = FormData()
            form.add_field(
                "image",
                png_bytes((3, 2)),
                filename="source.png",
                content_type="image/png",
            )
            form.add_field(
                "mask",
                transparent_white_mask_bytes((3, 2)),
                filename="mask.png",
                content_type="image/png",
            )
            form.add_field("name", "Browser edit")
            form.add_field("kind", "edit")
            form.add_field(
                "metadata",
                json.dumps({"operations": ["mask"], "canvas": {"width": 3, "height": 2}}),
            )
            response = await client.post(
                "/assets", data=form, headers=mutation_headers
            )
            self.assertEqual(response.status, 201)
            self.assertEqual(response.headers["Cache-Control"], "no-store, max-age=0")
            created = (await response.json())["asset"]
            self.assertEqual(created["kind"], "edit")

            mask_response = await client.get(
                f"/assets/{created['asset_id']}/mask",
                headers={"Sec-Fetch-Site": "same-origin"},
            )
            self.assertEqual(mask_response.status, 200)
            self.assertTrue(await mask_response.read())
            loaded = studio_assets.load_asset_mask(created["asset_id"])
            assert loaded is not None
            self.assertEqual(loaded.getpixel((0, 0)), 0)
            self.assertEqual(loaded.getpixel((1, 0)), 255)

            duplicate = FormData()
            for filename in ("one.png", "two.png"):
                duplicate.add_field(
                    "image",
                    png_bytes((3, 2)),
                    filename=filename,
                    content_type="image/png",
                )
            duplicate_response = await client.post(
                "/assets", data=duplicate, headers=mutation_headers
            )
            self.assertEqual(duplicate_response.status, 400)
            self.assertIn("duplicate field", (await duplicate_response.json())["error"])

            too_large = FormData()
            too_large.add_field(
                "image",
                png_bytes((3, 2)),
                filename="too-large.png",
                content_type="image/png",
            )
            with patch.object(routes, "MAX_IMAGE_BYTES", 4):
                too_large_response = await client.post(
                    "/assets", data=too_large, headers=mutation_headers
                )
            self.assertEqual(too_large_response.status, 413)

            deleted = await client.delete(
                f"/assets/{created['asset_id']}",
                json={"confirm": True},
                headers=mutation_headers,
            )
            self.assertEqual(deleted.status, 200)
            self.assertTrue((await deleted.json())["removed"])

    async def test_normal_same_origin_reads_and_cross_site_rejection(self) -> None:
        with patch.object(routes, "list_assets", return_value=[]):
            response = await routes.get_assets_handler(StudioRequest())
            cross_site = await routes.get_assets_handler(
                StudioRequest(
                    origin="https://attacker.invalid",
                    fetch_site="cross-site",
                )
            )

        self.assertEqual(response.status, 200)
        self.assertEqual(response_json(response), {"ok": True, "assets": []})
        self.assertEqual(cross_site.status, 403)

    async def test_json_import_media_read_and_confirmed_delete(self) -> None:
        local_id = ledger.create_job(
            media_type="image",
            model_id="test/image",
            prompt="private prompt that must never be returned",
            request_summary={"private": "not public"},
            request_fingerprint={"private": True},
        )
        output = studio_assets.job_output_directory() / "route-result.png"
        output.write_bytes(png_bytes())
        ledger.update_job(local_id, status="completed", output_path=str(output))
        body = json.dumps(
            {
                "source_job_id": local_id,
                "name": "Route asset",
                "metadata": {"favorite": True},
            }
        ).encode("utf-8")

        missing_header = await routes.create_asset_handler(
            StudioRequest(body, origin="http://127.0.0.1:8188")
        )
        created_response = await routes.create_asset_handler(
            StudioRequest(
                body,
                origin="http://127.0.0.1:8188",
                mutation_header=True,
            )
        )
        created = response_json(created_response)["asset"]

        self.assertEqual(missing_header.status, 403)
        self.assertEqual(created_response.status, 201)
        self.assertNotIn(self.temp_dir.name, created_response.text)
        self.assertNotIn("private prompt", created_response.text)

        media_response = await routes.get_asset_media_handler(
            StudioRequest(match_info={"asset_id": created["asset_id"], "part": "image"})
        )
        self.assertIsInstance(media_response, web.FileResponse)
        self.assertEqual(media_response.content_type, "image/png")
        self.assertEqual(media_response.headers["Cross-Origin-Resource-Policy"], "same-origin")

        delete_body = json.dumps({"confirm": True}).encode("utf-8")
        deleted = await routes.delete_asset_handler(
            StudioRequest(
                delete_body,
                match_info={"asset_id": created["asset_id"]},
                origin="http://127.0.0.1:8188",
                mutation_header=True,
            )
        )
        self.assertEqual(deleted.status, 200)
        self.assertTrue(response_json(deleted)["removed"])

    async def test_completed_job_artifact_route_and_public_projection(self) -> None:
        local_id = ledger.create_job(
            media_type="video",
            model_id="test/video",
            prompt="private",
            request_summary={},
            request_fingerprint={},
        )
        output = studio_assets.job_output_directory() / "clip.mp4"
        output.write_bytes(b"\x00\x00\x00\x18ftypmp42safe-test")
        ledger.update_job(local_id, status="completed", output_path=str(output))
        job = ledger.get_job(local_id)
        assert job is not None

        public = routes._public_job(job)
        artifact = await routes.get_job_artifact_handler(
            StudioRequest(match_info={"identifier": local_id})
        )

        self.assertEqual(public["artifact_url"], f"/openrouter_studio/jobs/{local_id}/artifact")
        self.assertNotIn(self.temp_dir.name, json.dumps(public))
        self.assertIsInstance(artifact, web.FileResponse)
        self.assertEqual(artifact.content_type, "video/mp4")


if __name__ == "__main__":
    unittest.main()
