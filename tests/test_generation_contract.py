from __future__ import annotations

import ast
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from openrouter_studio.client import OpenRouterClient


ROOT = Path(__file__).resolve().parents[1]


class GenerationNodeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.nodes_source = (ROOT / "openrouter_studio" / "nodes.py").read_text(
            encoding="utf-8"
        )
        cls.nodes_tree = ast.parse(cls.nodes_source)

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
                "rerun_nonce",
            ],
        )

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
