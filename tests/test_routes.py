from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import web

from openrouter_studio import config, routes


class Request:
    def __init__(self, *, query=None, match_info=None) -> None:
        self.query = query or {}
        self.match_info = match_info or {}


class BodyStream:
    def __init__(self, body: bytes) -> None:
        self.body = body

    async def iter_chunked(self, size: int):
        for offset in range(0, len(self.body), size):
            yield self.body[offset : offset + size]


class CredentialRequest:
    def __init__(
        self,
        body: bytes = b"",
        *,
        content_type: str = "application/json",
        remote: str | None = "127.0.0.1",
        host: str = "127.0.0.1:8188",
        origin: str | None = "http://127.0.0.1:8188",
        scheme: str = "http",
        fetch_site: str | None = "same-origin",
        setup_header: str | None = "1",
        content_length: int | None = None,
    ) -> None:
        self.remote = remote
        self.scheme = scheme
        self.content_type = content_type
        self.content_length = len(body) if content_length is None else content_length
        self.content = BodyStream(body)
        self.headers = {"Host": host, "Content-Type": content_type}
        if origin is not None:
            self.headers["Origin"] = origin
        if fetch_site is not None:
            self.headers["Sec-Fetch-Site"] = fetch_site
        if setup_header is not None:
            self.headers["X-OpenRouter-Studio-Setup"] = setup_header


def response_json(response: web.Response):
    return json.loads(response.text)


class RouteProjectionTests(unittest.TestCase):
    def test_credential_source_never_reveals_key_or_local_path(self) -> None:
        with patch.object(
            routes,
            "key_status",
            return_value={
                "configured": True,
                "source": "/private/user/__openrouter_studio/credentials.json",
            },
        ):
            status = routes._credentials_public_status()

        self.assertEqual(status["source"], "secure local file")
        self.assertNotIn("private", json.dumps(status))
        self.assertNotIn("credentials.json", json.dumps(status))

    def test_job_projection_omits_private_ledger_fields_and_redacts_errors(self) -> None:
        public = routes._public_job(
            {
                "local_job_id": "local-id",
                "provider_job_id": "provider-id",
                "model_id": "model/id",
                "request_summary": {"prompt": "private prompt"},
                "prompt_hash": "private-hash",
                "request_hash": "private-hash",
                "output_path": "/private/output/video.mp4",
                "error": "Authorization: Bearer sk-or-v1-super-secret",
            }
        )

        encoded = json.dumps(public)
        self.assertNotIn("private prompt", encoded)
        self.assertNotIn("private-hash", encoded)
        self.assertNotIn("/private/output", encoded)
        self.assertNotIn("sk-or", encoded)
        self.assertEqual(public["output_name"], "video.mp4")
        self.assertIn("reference_summary", public)
        self.assertFalse(public["reference_summary"]["available"])

    def test_reference_summary_exposes_only_safe_derived_provenance(self) -> None:
        digest = "a" * 64
        job = {
            "local_job_id": "local-id",
            "provider_job_id": "provider-id",
            "media_type": "video",
            "model_id": "video/model",
            "status": "completed",
            "request_summary": {
                "model": "video/model",
                "prompt": {"sha256": "b" * 64, "chars": 123},
                "callback_url": {"url_sha256": "c" * 64, "chars": 44},
                "input_references": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": {"data_url_sha256": digest, "chars": 4_096}
                        },
                    },
                    {
                        "type": "video_url",
                        "video_url": {
                            "url": {"url_sha256": digest, "chars": 70}
                        },
                    },
                    {
                        "type": "audio_url",
                        "audio_url": {"url": {"chars": 80}},
                    },
                    {
                        "type": "private_url",
                        "private_url": {"url": "https://private.invalid"},
                    },
                ],
                "frame_images": [
                    {
                        "type": "image_url",
                        "frame_type": "first_frame",
                        "image_url": {
                            "url": {"data_url_sha256": digest, "chars": 3_000}
                        },
                    }
                ],
                "studio_reference_manifest": [
                    {
                        "ordinal": 1,
                        "asset_id": "123e4567-e89b-42d3-a456-426614174000",
                        "role": "subject",
                        "mention": "explicit",
                        "input_slot": "reference_image_1",
                        "prompt": "private prompt",
                        "url": "https://private.invalid",
                    },
                    {
                        "ordinal": 4,
                        "asset_id": "123e4567-e89b-42d3-a456-426614174001",
                        "role": "first_frame",
                        "mention": "guided",
                        "input_slot": "first_frame",
                    },
                    {
                        "ordinal": 5,
                        "asset_id": "../../private-file",
                        "role": "untrusted",
                        "mention": "@image_ref5",
                        "input_slot": "../../private",
                    },
                ],
            },
        }

        reference = routes._public_reference_summary(job)

        self.assertTrue(reference["available"])
        self.assertEqual(reference["attached_count"], 2)
        self.assertEqual(reference["input_count"], 3)
        self.assertEqual(reference["frame_count"], 1)
        self.assertEqual(reference["total"], 4)
        self.assertEqual(reference["encoded_count"], 3)
        self.assertEqual(reference["types"], ["image", "video", "audio"])
        self.assertEqual(reference["sources"], ["input_references", "frame_images"])
        self.assertEqual(reference["submission_evidence"], "provider_responded")
        self.assertEqual(
            reference["items"][0]["asset_id"],
            "123e4567-e89b-42d3-a456-426614174000",
        )
        self.assertFalse(reference["items"][2]["encoded"])
        self.assertEqual(reference["items"][3]["input_slot"], "first_frame")

        encoded = json.dumps(reference)
        for private in (
            digest,
            "sha256",
            "chars",
            "url",
            "prompt",
            "private.invalid",
            "../../",
        ):
            with self.subTest(private=private):
                self.assertNotIn(private, encoded)

    def test_reference_manifest_reconciles_mixed_containers_by_input_slot(self) -> None:
        digest = "d" * 64
        frame_asset = "123e4567-e89b-42d3-a456-426614174010"
        guide_asset = "123e4567-e89b-42d3-a456-426614174011"
        summary = routes._public_reference_summary(
            {
                "media_type": "video",
                "status": "completed",
                "request_summary": {
                    "model": "legacy/mixed-video",
                    # Payload containers are stored input references first, even
                    # though this older UI displayed its frame first.
                    "input_references": [
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": {
                                    "data_url_sha256": digest,
                                    "chars": 2_000,
                                }
                            },
                        }
                    ],
                    "frame_images": [
                        {
                            "type": "image_url",
                            "frame_type": "first_frame",
                            "image_url": {
                                "url": {
                                    "data_url_sha256": digest,
                                    "chars": 3_000,
                                }
                            },
                        }
                    ],
                    "studio_reference_manifest": [
                        {
                            "ordinal": 1,
                            "asset_id": frame_asset,
                            "role": "first_frame",
                            "mention": "guided",
                            "input_slot": "first_frame",
                        },
                        {
                            "ordinal": 2,
                            "asset_id": guide_asset,
                            "role": "style",
                            "mention": "explicit",
                            "input_slot": "reference_image_1",
                        },
                    ],
                },
            }
        )

        self.assertEqual(summary["encoded_count"], 2)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(
            [
                (item["ordinal"], item["asset_id"], item["input_slot"], item["source"])
                for item in summary["items"]
            ],
            [
                (1, frame_asset, "first_frame", "frame_images"),
                (2, guide_asset, "reference_image_1", "input_references"),
            ],
        )

    def test_reference_reconciliation_prevents_slot_collisions_and_keeps_legacy_fallback(self) -> None:
        digest = "e" * 64
        first_asset = "123e4567-e89b-42d3-a456-426614174020"
        duplicate_asset = "123e4567-e89b-42d3-a456-426614174021"
        reference = {
            "type": "image_url",
            "image_url": {
                "url": {"data_url_sha256": digest, "chars": 2_000}
            },
        }
        collision = routes._public_reference_summary(
            {
                "media_type": "image",
                "status": "completed",
                "request_summary": {
                    "model": "image/model",
                    "input_references": [reference],
                    "studio_reference_manifest": [
                        {
                            "ordinal": 1,
                            "asset_id": first_asset,
                            "role": "subject",
                            "input_slot": "reference_image_1",
                        },
                        {
                            "ordinal": 2,
                            "asset_id": duplicate_asset,
                            "role": "style",
                            "input_slot": "reference_image_1",
                        },
                    ],
                },
            }
        )
        self.assertEqual(collision["encoded_count"], 1)
        self.assertEqual(collision["total"], 1)
        self.assertEqual(collision["items"][0]["asset_id"], first_asset)
        self.assertTrue(collision["items"][0]["encoded"])
        self.assertEqual(collision["items"][1]["asset_id"], duplicate_asset)
        self.assertFalse(collision["items"][1]["encoded"])
        self.assertNotIn("source", collision["items"][1])

        legacy = routes._public_reference_summary(
            {
                "media_type": "image",
                "status": "completed",
                "request_summary": {
                    "model": "image/model",
                    "input_references": [reference],
                    "studio_reference_manifest": [
                        {
                            "ordinal": 1,
                            "asset_id": first_asset,
                            "role": "subject",
                        }
                    ],
                },
            }
        )
        self.assertEqual(legacy["items"][0]["asset_id"], first_asset)
        self.assertTrue(legacy["items"][0]["encoded"])

    def test_job_projection_never_reflects_hostile_error_or_status_text(self) -> None:
        hostile = (
            "private prompt; https://example.invalid/private?token=abc; "
            "data:image/png;base64,PRIVATE; /Users/private/output.png; "
            "Authorization: Bearer sk-or-v1-super-secret"
        )
        public = routes._public_job(
            {
                "local_job_id": "local-id",
                "media_type": "image",
                "model_id": "image/model",
                "status": hostile,
                "error": hostile,
                "request_summary": {"model": "image/model"},
            }
        )

        self.assertEqual(public["status"], "unknown")
        self.assertEqual(
            public["error"],
            "Generation encountered an error. Check local server logs for details.",
        )
        encoded = json.dumps(public)
        for private in (
            "private prompt",
            "example.invalid",
            "data:image",
            "/Users/private",
            "sk-or-v1",
            "super-secret",
        ):
            with self.subTest(private=private):
                self.assertNotIn(private, encoded)

    def test_reference_summary_availability_and_submission_evidence_are_honest(self) -> None:
        unavailable = (
            {},
            {"request_summary": {"resume_provider_job_id": "provider-private"}},
            {
                "media_type": "video",
                "status": "resuming",
                "request_summary": {"resume_provider_job_id": "provider-private"},
            },
        )
        for job in unavailable:
            with self.subTest(job=job):
                summary = routes._public_reference_summary(job)
                self.assertFalse(summary["available"])
                self.assertEqual(summary["submission_evidence"], "unknown")
                self.assertEqual(summary["items"], [])

        base = {
            "media_type": "image",
            "request_summary": {"model": "image/model", "n": 1},
        }
        expected = {
            "prepared": "not_started",
            "submitting": "dispatch_started",
            "submission_unknown": "outcome_unknown",
            "completed": "provider_responded",
            "unexpected-local-state": "unknown",
        }
        for status, evidence in expected.items():
            with self.subTest(status=status):
                summary = routes._public_reference_summary({**base, "status": status})
                self.assertTrue(summary["available"])
                self.assertEqual(summary["total"], 0)
                self.assertEqual(summary["encoded_count"], 0)
                self.assertEqual(summary["submission_evidence"], evidence)


class RouteHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_status_and_filtered_catalog_are_local_safe_reads(self) -> None:
        catalog = {
            "schema_version": 1,
            "fetched_at": "2026-08-03T00:00:00Z",
            "source": "test",
            "images": [{"id": "image/model"}],
            "videos": [{"id": "minimax/hailuo-3"}],
        }
        with (
            patch.object(routes, "get_catalog", return_value=catalog),
            patch.object(
                routes,
                "key_status",
                return_value={
                    "configured": True,
                    "source": "OPENROUTER_API_KEY environment variable",
                },
            ),
        ):
            status_response = await routes.get_status_handler(Request())
            catalog_response = await routes.get_catalog_handler(
                Request(query={"media": "video", "model": "minimax/hailuo-3"})
            )

        status = response_json(status_response)
        filtered = response_json(catalog_response)
        self.assertEqual(status["credentials"]["source"], "environment")
        self.assertEqual(status["catalog"]["counts"], {"images": 1, "videos": 1})
        self.assertEqual(filtered["videos"], [{"id": "minimax/hailuo-3"}])
        self.assertNotIn("images", filtered)
        self.assertEqual(status_response.headers["Cache-Control"], "no-store, max-age=0")

    async def test_catalog_refresh_calls_only_refresh_primitive(self) -> None:
        catalog = {
            "schema_version": 1,
            "source": "test",
            "images": [{"id": "image/model"}],
            "videos": [{"id": "video/model"}],
        }
        refresh = AsyncMock(return_value=catalog)
        with patch.object(routes, "refresh_catalog", refresh):
            response = await routes.refresh_catalog_handler(Request())

        refresh.assert_awaited_once_with()
        self.assertEqual(response.status, 200)
        self.assertEqual(
            response_json(response)["catalog"]["counts"],
            {"images": 1, "videos": 1},
        )

    async def test_techniques_route_returns_public_recipe_graphs(self) -> None:
        response = await routes.get_techniques_handler(Request())
        body = response_json(response)

        self.assertEqual(response.status, 200)
        self.assertEqual(body["schema_version"], 1)
        self.assertEqual(len(body["techniques"]), 6)
        self.assertTrue(body["techniques"][0]["graph"]["nodes"])
        encoded = json.dumps(body)
        self.assertNotIn("api_key", encoded.lower())
        self.assertNotIn("authorization", encoded.lower())

    async def test_jobs_route_returns_only_projected_rows(self) -> None:
        rows = [
            {
                "local_job_id": "local-id",
                "model_id": "model/id",
                "status": "completed",
                "request_summary": {"prompt": "private"},
                "prompt_hash": "private-hash",
            }
        ]
        with patch.object(routes, "recent_jobs", return_value=rows):
            response = await routes.get_jobs_handler(Request(query={"limit": "1"}))

        encoded = response.text
        self.assertEqual(response.status, 200)
        self.assertNotIn("private", encoded)
        self.assertNotIn("prompt_hash", encoded)


class CredentialRouteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.environment = patch.dict(
            os.environ,
            {"OPENROUTER_STUDIO_DATA_DIR": self.temp_dir.name},
            clear=True,
        )
        self.environment.start()
        self.api_key = "sk-or-v1-" + ("a" * 32)

    def tearDown(self) -> None:
        self.environment.stop()
        self.temp_dir.cleanup()

    def request_with_json(self, value, **kwargs) -> CredentialRequest:
        return CredentialRequest(json.dumps(value).encode("utf-8"), **kwargs)

    async def test_save_and_disconnect_use_only_private_credential_store(self) -> None:
        save_response = await routes.configure_credentials_handler(
            self.request_with_json({"api_key": self.api_key})
        )
        save_body = response_json(save_response)

        self.assertEqual(save_response.status, 200)
        self.assertEqual(
            save_body,
            {
                "ok": True,
                "credentials": {
                    "configured": True,
                    "source": "secure local file",
                },
                "message": "OpenRouter credential saved securely",
            },
        )
        self.assertNotIn(self.api_key, save_response.text)
        self.assertEqual(config.read_config(), {"api_key": self.api_key})
        self.assertEqual(
            save_response.headers["Content-Security-Policy"],
            "default-src 'none'; frame-ancestors 'none'",
        )
        self.assertEqual(
            save_response.headers["Cross-Origin-Resource-Policy"],
            "same-origin",
        )
        self.assertNotIn("Access-Control-Allow-Origin", save_response.headers)
        if os.name != "nt":
            self.assertEqual(
                stat.S_IMODE(config.credentials_path().stat().st_mode),
                0o600,
            )

        disconnect_response = await routes.disconnect_credentials_handler(
            self.request_with_json({"confirm": True})
        )
        self.assertEqual(disconnect_response.status, 200)
        self.assertEqual(
            response_json(disconnect_response)["credentials"],
            {"configured": False, "source": None},
        )
        self.assertFalse(config.credentials_path().exists())

    async def test_cross_origin_and_non_loopback_requests_fail_before_save(self) -> None:
        requests = (
            self.request_with_json(
                {"api_key": self.api_key},
                origin="https://attacker.invalid",
            ),
            self.request_with_json({"api_key": self.api_key}, remote="192.168.1.5"),
            self.request_with_json({"api_key": self.api_key}, origin=None),
            self.request_with_json(
                {"api_key": self.api_key},
                fetch_site="cross-site",
            ),
            self.request_with_json(
                {"api_key": self.api_key},
                host="attacker.invalid:8188",
                origin="http://attacker.invalid:8188",
            ),
            self.request_with_json(
                {"api_key": self.api_key},
                setup_header=None,
            ),
            self.request_with_json(
                {"api_key": self.api_key},
                setup_header="0",
            ),
        )
        with patch.object(routes, "store_api_key") as store:
            for request in requests:
                response = await routes.configure_credentials_handler(request)
                self.assertEqual(response.status, 403)
                self.assertNotIn(self.api_key, response.text)
        store.assert_not_called()

    async def test_only_json_with_exact_api_key_field_and_format_is_accepted(self) -> None:
        invalid_requests = (
            CredentialRequest(
                f"api_key={self.api_key}".encode(),
                content_type="application/x-www-form-urlencoded",
            ),
            self.request_with_json({"api_key": "not-an-openrouter-key"}),
            self.request_with_json({"api_key": self.api_key, "verify": True}),
            self.request_with_json({"api_key": self.api_key, "replace": False}),
            CredentialRequest(
                (
                    '{"api_key":"sk-or-v1-aaaaaaaaaaaaaaaa",'
                    '"api_key":"sk-or-v1-bbbbbbbbbbbbbbbb"}'
                ).encode()
            ),
        )
        with patch.object(routes, "store_api_key") as store:
            responses = [
                await routes.configure_credentials_handler(request)
                for request in invalid_requests
            ]

        self.assertEqual(
            [response.status for response in responses],
            [415, 400, 400, 400, 400],
        )
        store.assert_not_called()

    async def test_environment_key_cannot_be_shadowed_or_disconnected(self) -> None:
        with (
            patch.dict(os.environ, {"OPENROUTER_API_KEY": self.api_key}),
            patch.object(routes, "store_api_key") as store,
            patch.object(routes, "delete_stored_api_key") as delete,
        ):
            save = await routes.configure_credentials_handler(
                self.request_with_json({"api_key": self.api_key})
            )
            disconnect = await routes.disconnect_credentials_handler(
                self.request_with_json({"confirm": True})
            )

        self.assertEqual(save.status, 409)
        self.assertEqual(disconnect.status, 409)
        self.assertEqual(response_json(save)["credentials"]["source"], "environment")
        self.assertEqual(
            response_json(disconnect)["credentials"]["source"],
            "environment",
        )
        store.assert_not_called()
        delete.assert_not_called()

    async def test_body_size_and_delete_fields_are_bounded(self) -> None:
        oversized = CredentialRequest(
            b"{}",
            content_length=routes._MAX_CREDENTIAL_BODY_BYTES + 1,
        )
        oversized_response = await routes.configure_credentials_handler(oversized)
        fields_response = await routes.disconnect_credentials_handler(
            self.request_with_json({"confirm": False})
        )

        self.assertEqual(oversized_response.status, 413)
        self.assertEqual(fields_response.status, 400)

    async def test_existing_local_key_requires_explicit_replace(self) -> None:
        first_key = self.api_key
        second_key = "sk-or-v1-" + ("b" * 32)
        first = await routes.configure_credentials_handler(
            self.request_with_json({"api_key": first_key})
        )
        refused = await routes.configure_credentials_handler(
            self.request_with_json({"api_key": second_key})
        )

        self.assertEqual(first.status, 200)
        self.assertEqual(refused.status, 409)
        self.assertTrue(response_json(refused)["requires_replace"])
        self.assertEqual(config.read_config(), {"api_key": first_key})

        replaced = await routes.configure_credentials_handler(
            self.request_with_json({"api_key": second_key, "replace": True})
        )
        self.assertEqual(replaced.status, 200)
        self.assertEqual(config.read_config(), {"api_key": second_key})

    def test_ipv4_ipv6_and_mapped_loopback_are_supported(self) -> None:
        self.assertTrue(routes._ip_is_loopback("127.0.0.1"))
        self.assertTrue(routes._ip_is_loopback("::1"))
        self.assertTrue(routes._ip_is_loopback("::ffff:127.0.0.1"))
        self.assertFalse(routes._ip_is_loopback("0.0.0.0"))
        self.assertFalse(routes._ip_is_loopback("192.168.1.5"))


class RouteRegistrationTests(unittest.TestCase):
    def test_registration_is_idempotent(self) -> None:
        route_table = web.RouteTableDef()
        prompt_server = type("PromptServer", (), {})
        prompt_server.instance = type("Instance", (), {"routes": route_table})()
        server_module = types.ModuleType("server")
        server_module.PromptServer = prompt_server

        with (
            patch.dict(sys.modules, {"server": server_module}),
            patch.object(routes, "_ROUTES_REGISTERED", False),
        ):
            self.assertTrue(routes.register_routes())
            self.assertTrue(routes.register_routes())

        self.assertEqual(len(list(route_table)), len(routes._ROUTE_SPECS))


if __name__ == "__main__":
    unittest.main()
