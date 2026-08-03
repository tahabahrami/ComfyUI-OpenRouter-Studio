from __future__ import annotations

import ast
import copy
import json
import re
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from openrouter_studio.client import OpenRouterClient
from openrouter_studio.payloads import redact_payload


ROOT = Path(__file__).resolve().parents[1]


class GenerationNodeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.nodes_source = (ROOT / "openrouter_studio" / "nodes.py").read_text(
            encoding="utf-8"
        )
        cls.nodes_tree = ast.parse(cls.nodes_source)
        helper_names = {
            "MAX_STUDIO_REFERENCE_MANIFEST_ITEMS",
            "MAX_STUDIO_REFERENCE_MANIFEST_CHARS",
            "_STUDIO_REFERENCE_ROLES",
            "_STUDIO_REFERENCE_MENTIONS",
            "_STUDIO_REFERENCE_INPUT_SLOTS",
            "_STUDIO_REFERENCE_ASSET_ID",
            "_STUDIO_REFERENCE_NUMBERED_SLOT",
        }
        helper_nodes = []
        for node in cls.nodes_tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id in helper_names
                for target in node.targets
            ):
                helper_nodes.append(node)
            elif isinstance(node, ast.FunctionDef) and node.name in {
                "_sanitize_studio_reference_manifest",
                "_local_request_summary",
            }:
                helper_nodes.append(node)
        namespace = {
            "Any": Any,
            "json": json,
            "re": re,
            "redact_payload": redact_payload,
        }
        exec(compile(ast.Module(body=helper_nodes, type_ignores=[]), "nodes.py", "exec"), namespace)
        cls.max_manifest_items = namespace["MAX_STUDIO_REFERENCE_MANIFEST_ITEMS"]
        cls.max_manifest_chars = namespace["MAX_STUDIO_REFERENCE_MANIFEST_CHARS"]
        cls.sanitize_manifest = staticmethod(namespace["_sanitize_studio_reference_manifest"])
        cls.local_request_summary = staticmethod(namespace["_local_request_summary"])

    def _execute_arguments(self, class_name: str) -> list[str]:
        node_class = next(
            node
            for node in self.nodes_tree.body
            if isinstance(node, ast.ClassDef) and node.name == class_name
        )
        execute = next(
            node
            for node in node_class.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "execute"
        )
        return [argument.arg for argument in execute.args.args]

    def test_image_and_video_have_no_separate_run_confirmation_input(self) -> None:
        self.assertNotIn("confirm_paid_generation", self.nodes_source)
        self.assertNotIn(
            "confirm_paid_generation",
            (ROOT / "web" / "openrouter_studio.js").read_text(encoding="utf-8"),
        )

    def test_image_execute_requires_only_generation_settings(self) -> None:
        self.assertEqual(
            self._execute_arguments("OpenRouterStudioImage"),
            [
                "cls",
                "model",
                "strict_validation",
                "save_raw_artifacts",
                "reference_max_megapixels",
                "request_timeout_seconds",
                "studio_reference_manifest",
                "rerun_nonce",
            ],
        )

    def test_video_execute_requires_only_generation_settings(self) -> None:
        self.assertEqual(
            self._execute_arguments("OpenRouterStudioVideo"),
            [
                "cls",
                "model",
                "strict_validation",
                "reference_max_megapixels",
                "callback_url",
                "poll_interval_seconds",
                "poll_timeout_seconds",
                "studio_reference_manifest",
                "rerun_nonce",
            ],
        )

    def test_reference_manifest_is_bounded_and_strictly_allowlisted(self) -> None:
        raw = [
            {
                "asset_id": "123e4567-e89b-42d3-a456-426614174000",
                "ordinal": 1,
                "role": "Subject",
                "mention": "explicit",
                "input_slot": "reference_images",
                "prompt": "must not persist",
                "url": "https://private.invalid/reference.png",
                "secret": "sk-or-v1-private",
            },
            {
                "asset_id": "../../private/file",
                "ordinal": 2,
                "role": "invented-role",
                "mention": "@image_ref2",
                "input_slot": "../../bad",
                "unexpected": {"nested": "private"},
            },
            {
                "asset_id": "123e4567-e89b-42d3-a456-426614174001",
                "ordinal": 1,
                "role": "style",
            },
            {"asset_id": "wrong", "ordinal": True, "role": "style"},
        ]
        raw.extend(
            {
                "asset_id": f"123e4567-e89b-42d3-a456-{index:012x}",
                "ordinal": index,
                "role": "style",
            }
            for index in range(3, 80)
        )

        sanitized = self.sanitize_manifest(json.dumps(raw))

        self.assertLessEqual(len(sanitized), self.max_manifest_items)
        self.assertEqual(
            sanitized[0],
            {
                "asset_id": "123e4567-e89b-42d3-a456-426614174000",
                "ordinal": 1,
                "role": "subject",
                "mention": "explicit",
                "input_slot": "reference_images",
            },
        )
        self.assertNotIn(2, {item["ordinal"] for item in sanitized})
        encoded = json.dumps(sanitized)
        self.assertNotIn("prompt", encoded)
        self.assertNotIn("private", encoded)
        self.assertNotIn("secret", encoded)
        self.assertEqual(
            self.sanitize_manifest("[" + (" " * self.max_manifest_chars) + "]"),
            [],
        )

    def test_manifest_changes_only_redacted_local_summary_not_provider_payload(self) -> None:
        payload = {
            "model": "example/image",
            "prompt": "private creative prompt",
            "input_references": [
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,AAAA"},
                }
            ],
        }
        original = copy.deepcopy(payload)
        manifest = json.dumps(
            [
                {
                    "asset_id": "123e4567-e89b-42d3-a456-426614174000",
                    "ordinal": 1,
                    "role": "subject",
                    "mention": "guided",
                    "input_slot": "reference_image_1",
                }
            ]
        )

        request_summary = self.local_request_summary(payload, manifest)

        self.assertEqual(payload, original)
        self.assertNotIn("studio_reference_manifest", payload)
        self.assertEqual(
            request_summary["studio_reference_manifest"][0]["asset_id"],
            "123e4567-e89b-42d3-a456-426614174000",
        )
        self.assertNotEqual(request_summary["prompt"], payload["prompt"])

    def test_generation_calls_keep_raw_payload_for_fingerprint_and_provider(self) -> None:
        for class_name, client_method in (
            ("OpenRouterStudioImage", "generate_image"),
            ("OpenRouterStudioVideo", "submit_video"),
        ):
            node_class = next(
                node
                for node in self.nodes_tree.body
                if isinstance(node, ast.ClassDef) and node.name == class_name
            )
            execute = next(
                node
                for node in node_class.body
                if isinstance(node, ast.AsyncFunctionDef) and node.name == "execute"
            )
            create_calls = [
                node
                for node in ast.walk(execute)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "create_job"
            ]
            self.assertEqual(len(create_calls), 1)
            fingerprint = next(
                keyword.value
                for keyword in create_calls[0].keywords
                if keyword.arg == "request_fingerprint"
            )
            self.assertIsInstance(fingerprint, ast.Name)
            self.assertEqual(fingerprint.id, "payload")

            provider_calls = [
                node
                for node in ast.walk(execute)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == client_method
            ]
            self.assertEqual(len(provider_calls), 1)
            self.assertIsInstance(provider_calls[0].args[0], ast.Name)
            self.assertEqual(provider_calls[0].args[0].id, "payload")

    def test_public_copy_does_not_advertise_the_removed_gate(self) -> None:
        public_files = [
            ROOT / "README.md",
            ROOT / "INSTALL_FIRST.txt",
            ROOT / "assets" / "banner.svg",
            ROOT / "docs" / "SECURITY_AND_RECOVERY.md",
            ROOT / "examples" / "README.md",
        ]
        forbidden = ("confirm paid generation", "paid-run safety gate")
        for path in public_files:
            content = path.read_text(encoding="utf-8").lower()
            for phrase in forbidden:
                with self.subTest(path=path.name, phrase=phrase):
                    self.assertNotIn(phrase, content)


class ClientSubmissionContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_image_submission_is_one_non_retried_post(self) -> None:
        client = OpenRouterClient(require_key=False)
        payload = {"model": "example/image", "prompt": "test"}
        request = AsyncMock(return_value={"images": []})

        with patch.object(client, "_request_json", request):
            await client.generate_image(payload)

        request.assert_awaited_once_with(
            "POST", "/images", payload=payload, retries=0
        )

    async def test_video_submission_is_one_non_retried_post(self) -> None:
        client = OpenRouterClient(require_key=False)
        payload = {"model": "example/video", "prompt": "test"}
        request = AsyncMock(return_value={"id": "job-example"})

        with patch.object(client, "_request_json", request):
            await client.submit_video(payload)

        request.assert_awaited_once_with(
            "POST", "/videos", payload=payload, retries=0
        )


if __name__ == "__main__":
    unittest.main()
