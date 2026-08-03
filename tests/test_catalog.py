from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openrouter_studio import catalog


ROOT = Path(__file__).resolve().parents[1]


class BundledCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.environment = patch.dict(
            os.environ,
            {
                "OPENROUTER_STUDIO_DATA_DIR": self.temp_dir.name,
                "OPENROUTER_STUDIO_OFFLINE": "1",
            },
            clear=False,
        )
        self.environment.start()
        catalog._MEMORY = None

    def tearDown(self) -> None:
        catalog._MEMORY = None
        self.environment.stop()
        self.temp_dir.cleanup()

    def test_snapshot_is_valid_and_has_expected_catalogue_counts(self) -> None:
        raw = json.loads((ROOT / "snapshots" / "catalog.json").read_text(encoding="utf-8"))

        self.assertEqual(raw["schema_version"], catalog.CATALOG_VERSION)
        self.assertEqual(len(raw["images"]), 38)
        self.assertEqual(len(raw["videos"]), 20)
        self.assertEqual(len({item["id"] for item in raw["images"]}), 38)
        self.assertEqual(len({item["id"] for item in raw["videos"]}), 20)

    def test_offline_catalog_uses_bundled_snapshot_without_network(self) -> None:
        with patch.object(catalog, "_live_catalog_sync", side_effect=AssertionError("network used")):
            result = catalog.get_catalog(force_refresh=True)

        self.assertEqual(result["source"], "bundled catalogue snapshot")
        self.assertEqual(len(result["images"]), 38)
        self.assertEqual(len(result["videos"]), 20)

    def test_priority_video_models_publish_expected_capabilities(self) -> None:
        h3 = catalog.model_by_id("video", "minimax/hailuo-3")
        seedance = catalog.model_by_id("video", "bytedance/seedance-2.0")
        fast = catalog.model_by_id("video", "bytedance/seedance-2.0-fast")

        self.assertIsNotNone(h3)
        self.assertIsNotNone(seedance)
        self.assertIsNotNone(fast)
        assert h3 is not None and seedance is not None and fast is not None

        self.assertEqual(h3["supported_resolutions"], ["2K"])
        self.assertEqual(h3["supported_durations"], list(range(5, 16)))
        self.assertEqual(h3["supported_frame_images"], ["first_frame", "last_frame"])
        self.assertEqual(h3["architecture"]["input_modalities"], ["text", "image", "video", "audio"])
        self.assertFalse(h3["seed"])
        self.assertTrue(h3["generate_audio"])

        self.assertEqual(seedance["supported_resolutions"], ["480p", "720p", "1080p", "4K"])
        self.assertEqual(fast["supported_resolutions"], ["480p", "720p"])
        self.assertTrue(seedance["seed"])
        self.assertTrue(fast["seed"])
        self.assertEqual(seedance["allowed_passthrough_parameters"], ["watermark", "req_key"])
        self.assertEqual(fast["allowed_passthrough_parameters"], ["watermark", "req_key"])

    def test_provider_routing_and_option_slugs_are_resolved_from_snapshot(self) -> None:
        gemini = catalog.model_by_id("image", "google/gemini-3-pro-image")
        h3 = catalog.model_by_id("video", "minimax/hailuo-3")
        assert gemini is not None and h3 is not None

        self.assertEqual(
            catalog.provider_tags(gemini),
            ["google-vertex/global", "google-ai-studio/global"],
        )
        self.assertEqual(
            catalog.provider_slug_for_route(gemini, "google-ai-studio/global"),
            "google-ai-studio/global",
        )
        self.assertEqual(catalog.provider_slug_for_route(h3, "minimax"), "minimax")
        self.assertEqual(catalog.passthrough_parameters(gemini), ["cachedContent"])
        self.assertEqual(catalog.passthrough_parameters(h3), ["aigc_watermark"])

    def test_model_merge_preserves_snapshot_metadata_and_tombstones_removed_models(self) -> None:
        snapshot = [
            {"id": "kept/model", "name": "Old", "special": {"maximum": 9}},
            {"id": "removed/model", "name": "Removed"},
        ]
        live = [{"id": "kept/model", "name": "New"}, {"id": "new/model", "name": "New"}]

        merged = catalog._merge_models(live, snapshot)
        by_id = {item["id"]: item for item in merged}

        self.assertEqual(by_id["kept/model"]["name"], "New")
        self.assertEqual(by_id["kept/model"]["special"], {"maximum": 9})
        self.assertNotIn("deprecated", by_id["new/model"])
        self.assertTrue(by_id["removed/model"]["deprecated"])

    def test_provider_helpers_support_nested_endpoint_response_shape(self) -> None:
        model = {
            "provider_tags": ["primary"],
            "provider_slugs": ["primary-slug"],
            "endpoint_details": {
                "data": {
                    "endpoints": [
                        {
                            "tag": "secondary",
                            "provider_slug": "secondary-slug",
                            "allowed_passthrough_parameters": ["custom"],
                        }
                    ]
                }
            },
        }

        self.assertEqual(catalog.provider_tags(model), ["primary", "secondary"])
        self.assertEqual(catalog.provider_slugs(model), ["primary-slug", "secondary-slug"])
        self.assertEqual(
            catalog.provider_slug_for_route(model, "secondary"), "secondary-slug"
        )
        self.assertEqual(catalog.passthrough_parameters(model), ["custom"])


if __name__ == "__main__":
    unittest.main()
