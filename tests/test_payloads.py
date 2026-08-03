from __future__ import annotations

import copy
import hashlib
import json
import unittest
from pathlib import Path

from openrouter_studio.payloads import (
    build_image_payload,
    build_video_payload,
    compact_metadata,
    estimate_video_cost,
    redact_payload,
    selected_video_size,
)
from openrouter_studio.specs import DEFAULT_SENTINEL


ROOT = Path(__file__).resolve().parents[1]


class SnapshotMixin:
    @classmethod
    def setUpClass(cls) -> None:
        snapshot = json.loads((ROOT / "snapshots" / "catalog.json").read_text(encoding="utf-8"))
        cls.images = {item["id"]: item for item in snapshot["images"]}
        cls.videos = {item["id"]: item for item in snapshot["videos"]}


class ImagePayloadTests(SnapshotMixin, unittest.TestCase):
    def test_normalized_image_payload_with_references_and_provider(self) -> None:
        metadata = self.images["bytedance-seed/seedream-4.5"]
        provider = {"only": ["bytedance-seed"]}
        payload = build_image_payload(
            model_metadata=metadata,
            model_config={
                "model": metadata["id"],
                "prompt": "  cinematic orange fox  ",
                "resolution": "2K",
                "aspect_ratio": "16:9",
                "n": 2,
                "seed": 1234,
                "output_compression": -1,
            },
            reference_urls=["data:image/png;base64,AAAA"],
            provider=provider,
            strict=True,
        )

        self.assertEqual(payload["prompt"], "cinematic orange fox")
        self.assertEqual(payload["resolution"], "2K")
        self.assertEqual(payload["aspect_ratio"], "16:9")
        self.assertEqual(payload["n"], 2)
        self.assertEqual(payload["seed"], 1234)
        self.assertNotIn("output_compression", payload)
        self.assertEqual(
            payload["input_references"],
            [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}],
        )
        self.assertIs(payload["provider"], provider)

    def test_numbered_reference_mentions_expand_and_duplicates_collapse(self) -> None:
        metadata = self.images["openai/gpt-image-2"]
        first = "data:image/png;base64,FIRST"
        second = "data:image/png;base64,SECOND"
        payload = build_image_payload(
            model_metadata=metadata,
            model_config={
                "model": metadata["id"],
                "prompt": "Keep @image_ref1's subject and use @IMAGE_REF2 for style.",
                "n": 1,
            },
            reference_urls=[first, first, second],
            provider=None,
            strict=True,
        )

        self.assertEqual(
            payload["prompt"],
            "Keep the first reference image's subject and use the second reference image for style.",
        )
        self.assertEqual(
            payload["input_references"],
            [
                {"type": "image_url", "image_url": {"url": first}},
                {"type": "image_url", "image_url": {"url": second}},
            ],
        )

    def test_reference_mentions_and_prompt_fail_with_actionable_errors(self) -> None:
        metadata = self.images["google/gemini-3-pro-image"]
        reference = "data:image/png;base64,AAAA"
        with self.assertRaisesRegex(ValueError, "still requires a text prompt"):
            build_image_payload(
                model_metadata=metadata,
                model_config={"model": metadata["id"], "prompt": "", "n": 1},
                reference_urls=[reference],
                provider=None,
                strict=True,
            )
        with self.assertRaisesRegex(ValueError, "@image_ref2.*only 1 unique"):
            build_image_payload(
                model_metadata=metadata,
                model_config={
                    "model": metadata["id"],
                    "prompt": "Use @image_ref2 as the subject.",
                    "n": 1,
                },
                reference_urls=[reference],
                provider=None,
                strict=True,
            )

    def test_strict_image_validation_rejects_unsupported_and_out_of_range_values(self) -> None:
        metadata = self.images["google/gemini-3-pro-image"]
        with self.assertRaisesRegex(ValueError, "quality is not advertised"):
            build_image_payload(
                model_metadata=metadata,
                model_config={"model": metadata["id"], "prompt": "x", "quality": "high", "n": 1},
                reference_urls=[],
                provider=None,
                strict=True,
            )
        with self.assertRaisesRegex(ValueError, "n must be at most 1"):
            build_image_payload(
                model_metadata=metadata,
                model_config={"model": metadata["id"], "prompt": "x", "n": 2},
                reference_urls=[],
                provider=None,
                strict=True,
            )
        with self.assertRaisesRegex(ValueError, "input_references must be at most 14"):
            build_image_payload(
                model_metadata=metadata,
                model_config={"model": metadata["id"], "prompt": "x", "n": 1},
                reference_urls=[f"https://example.invalid/{index}.png" for index in range(15)],
                provider=None,
                strict=True,
            )

    def test_endpoint_specific_metadata_prevents_union_only_4k_routing(self) -> None:
        union_metadata = self.images["google/gemini-3-pro-image"]
        endpoints = union_metadata["endpoint_details"]["endpoints"]
        vertex = next(item for item in endpoints if item["provider_tag"] == "google-vertex/global")
        endpoint_metadata = copy.deepcopy(union_metadata)
        endpoint_metadata["supported_parameters"] = vertex["supported_parameters"]

        union_payload = build_image_payload(
            model_metadata=union_metadata,
            model_config={"model": union_metadata["id"], "prompt": "x", "resolution": "4K", "n": 1},
            reference_urls=[],
            provider=None,
            strict=True,
        )
        self.assertEqual(union_payload["resolution"], "4K")
        with self.assertRaisesRegex(ValueError, "resolution='4K' is not supported"):
            build_image_payload(
                model_metadata=endpoint_metadata,
                model_config={"model": union_metadata["id"], "prompt": "x", "resolution": "4K", "n": 1},
                reference_urls=[],
                provider=None,
                strict=True,
            )

    def test_openai_compression_range_is_enforced(self) -> None:
        metadata = self.images["openai/gpt-image-2"]
        payload = build_image_payload(
            model_metadata=metadata,
            model_config={"model": metadata["id"], "prompt": "x", "n": 1, "output_compression": 75},
            reference_urls=[],
            provider=None,
            strict=True,
        )
        self.assertEqual(payload["output_compression"], 75)
        with self.assertRaisesRegex(ValueError, "output_compression must be at most 100"):
            build_image_payload(
                model_metadata=metadata,
                model_config={"model": metadata["id"], "prompt": "x", "n": 1, "output_compression": 101},
                reference_urls=[],
                provider=None,
                strict=True,
            )

    def test_empty_model_and_prompt_are_rejected(self) -> None:
        metadata = self.images["google/gemini-3-pro-image"]
        with self.assertRaisesRegex(ValueError, "model is required"):
            build_image_payload(
                model_metadata=metadata,
                model_config={"model": "", "prompt": "x"},
                reference_urls=[],
                provider=None,
                strict=True,
            )
        with self.assertRaisesRegex(ValueError, "prompt cannot be empty"):
            build_image_payload(
                model_metadata=metadata,
                model_config={"model": metadata["id"], "prompt": " ", "n": 1},
                reference_urls=[],
                provider=None,
                strict=True,
            )


class VideoPayloadTests(SnapshotMixin, unittest.TestCase):
    def test_h3_text_to_video_payload_keeps_2k_aspect_and_audio(self) -> None:
        metadata = self.videos["minimax/hailuo-3"]
        payload = build_video_payload(
            model_metadata=metadata,
            model_config={
                "model": metadata["id"],
                "prompt": "a precise dolly shot",
                "duration": 10,
                "resolution": "2K",
                "aspect_ratio": "21:9",
                "generate_audio": True,
            },
            frame_images=[],
            input_references=[],
            provider={"only": ["minimax"]},
            callback_url="https://example.invalid/openrouter/callback",
            strict=True,
        )

        self.assertEqual(payload["duration"], 10)
        self.assertEqual(payload["resolution"], "2K")
        self.assertEqual(payload["aspect_ratio"], "21:9")
        self.assertTrue(payload["generate_audio"])
        self.assertEqual(payload["callback_url"], "https://example.invalid/openrouter/callback")

    def test_h3_frame_mode_omits_aspect_ratio_and_rejects_seed(self) -> None:
        metadata = self.videos["minimax/hailuo-3"]
        frame = {"frame_type": "first_frame", "image_url": {"url": "data:image/png;base64,AAAA"}}
        payload = build_video_payload(
            model_metadata=metadata,
            model_config={
                "model": metadata["id"],
                "prompt": "animate",
                "duration": 5,
                "resolution": "2K",
                "aspect_ratio": "16:9",
            },
            frame_images=[frame],
            input_references=[],
            provider=None,
            callback_url="",
            strict=True,
        )
        self.assertEqual(payload["frame_images"], [frame])
        self.assertNotIn("aspect_ratio", payload)

        with self.assertRaisesRegex(ValueError, "deterministic seed"):
            build_video_payload(
                model_metadata=metadata,
                model_config={"model": metadata["id"], "prompt": "x", "duration": 5, "seed": 7},
                frame_images=[],
                input_references=[],
                provider=None,
                callback_url="",
                strict=True,
            )

    def test_seedance_payload_supports_seed_frames_and_multimodal_references(self) -> None:
        metadata = self.videos["bytedance/seedance-2.0"]
        references = [
            {"type": "image_url", "image_url": {"url": "https://example.invalid/ref.png"}},
            {"type": "video_url", "video_url": {"url": "https://example.invalid/ref.mp4"}},
            {"type": "audio_url", "audio_url": {"url": "https://example.invalid/ref.wav"}},
        ]
        payload = build_video_payload(
            model_metadata=metadata,
            model_config={
                "model": metadata["id"],
                "prompt": "consistent character performance",
                "duration": 15,
                "resolution": "4K",
                "aspect_ratio": "9:16",
                "generate_audio": True,
                "seed": 42,
            },
            frame_images=[],
            input_references=references,
            provider=None,
            callback_url="",
            strict=True,
        )

        self.assertEqual(payload["resolution"], "4K")
        self.assertEqual(payload["aspect_ratio"], "9:16")
        self.assertEqual(payload["seed"], 42)
        self.assertEqual(payload["input_references"], references)

    def test_seedance_fast_rejects_full_model_only_resolution(self) -> None:
        metadata = self.videos["bytedance/seedance-2.0-fast"]
        with self.assertRaisesRegex(ValueError, "supported_resolutions='1080p' is not supported"):
            build_video_payload(
                model_metadata=metadata,
                model_config={
                    "model": metadata["id"],
                    "prompt": "x",
                    "duration": 5,
                    "resolution": "1080p",
                },
                frame_images=[],
                input_references=[],
                provider=None,
                callback_url="",
                strict=True,
            )

    def test_exact_size_takes_precedence_over_resolution_and_ratio(self) -> None:
        metadata = self.videos["bytedance/seedance-2.0"]
        config = {
            "model": metadata["id"],
            "prompt": "x",
            "duration": 5,
            "size": "1280x720",
            "resolution": "4K",
            "aspect_ratio": "9:16",
        }
        payload = build_video_payload(
            model_metadata=metadata,
            model_config=config,
            frame_images=[],
            input_references=[],
            provider=None,
            callback_url="",
            strict=True,
        )

        self.assertEqual(payload["size"], "1280x720")
        self.assertNotIn("resolution", payload)
        self.assertNotIn("aspect_ratio", payload)
        self.assertEqual(selected_video_size(metadata, config), (1280, 720))

    def test_video_validation_rejects_bad_duration_frame_and_callback(self) -> None:
        metadata = self.videos["bytedance/seedance-2.0-fast"]
        base = {"model": metadata["id"], "prompt": "x", "duration": 5}
        with self.assertRaisesRegex(ValueError, "supported_durations=16"):
            build_video_payload(
                model_metadata=metadata,
                model_config={**base, "duration": 16},
                frame_images=[],
                input_references=[],
                provider=None,
                callback_url="",
                strict=True,
            )
        with self.assertRaisesRegex(ValueError, "does not advertise middle_frame"):
            build_video_payload(
                model_metadata=metadata,
                model_config=base,
                frame_images=[{"frame_type": "middle_frame"}],
                input_references=[],
                provider=None,
                callback_url="",
                strict=True,
            )
        with self.assertRaisesRegex(ValueError, "must use HTTPS"):
            build_video_payload(
                model_metadata=metadata,
                model_config=base,
                frame_images=[],
                input_references=[],
                provider=None,
                callback_url="http://example.invalid/callback",
                strict=True,
            )

    def test_promptless_video_needs_a_visual_or_reference_input(self) -> None:
        metadata = self.videos["minimax/hailuo-3"]
        with self.assertRaisesRegex(ValueError, "Provide a prompt"):
            build_video_payload(
                model_metadata=metadata,
                model_config={"model": metadata["id"], "prompt": "", "duration": 5},
                frame_images=[],
                input_references=[],
                provider=None,
                callback_url="",
                strict=True,
            )


class CostAndRedactionTests(SnapshotMixin, unittest.TestCase):
    def test_seedance_token_costs_match_documented_formula(self) -> None:
        full = self.videos["bytedance/seedance-2.0"]
        fast = self.videos["bytedance/seedance-2.0-fast"]
        config = {
            "duration": 5,
            "size": "1280x720",
            "resolution": "720p",
            "generate_audio": True,
        }

        # (1280 * 720 * 5 seconds * 24 fps / 1024) * per-video-token rate
        self.assertAlmostEqual(estimate_video_cost(full, config), 0.756, places=9)
        self.assertAlmostEqual(estimate_video_cost(fast, config), 0.6048, places=9)

    def test_resolution_ratio_mapping_drives_seedance_cost(self) -> None:
        model = self.videos["bytedance/seedance-2.0"]
        config = {
            "duration": 4,
            "size": DEFAULT_SENTINEL,
            "resolution": "4K",
            "aspect_ratio": "16:9",
            "generate_audio": False,
        }
        self.assertEqual(selected_video_size(model, config), (3840, 2160))
        expected = (3840 * 2160 * 4 * 24 / 1024) * 0.000007
        self.assertAlmostEqual(estimate_video_cost(model, config), expected, places=9)

    def test_h3_cost_includes_reference_images(self) -> None:
        model = self.videos["minimax/hailuo-3"]
        cost = estimate_video_cost(
            model,
            {"duration": 10, "resolution": "2K"},
            reference_image_count=2,
        )
        self.assertAlmostEqual(cost, 1.38, places=9)

    def test_duration_sku_audio_and_runway_minimum_are_applied(self) -> None:
        kling = self.videos["kwaivgi/kling-v3.0-pro"]
        self.assertAlmostEqual(
            estimate_video_cost(
                kling,
                {"duration": 5, "resolution": "720p", "generate_audio": True},
            ),
            0.84,
            places=9,
        )
        aleph = self.videos["runway/aleph-2"]
        self.assertAlmostEqual(
            estimate_video_cost(aleph, {"duration": 1, "resolution": "", "generate_audio": False}),
            0.56,
            places=9,
        )

    def test_unknown_pricing_or_missing_duration_returns_none(self) -> None:
        self.assertIsNone(estimate_video_cost({"pricing_skus": {}}, {"duration": 5}))
        self.assertIsNone(
            estimate_video_cost(self.videos["minimax/hailuo-3"], {"resolution": "2K"})
        )

    def test_payload_redaction_hashes_prompts_and_nested_data_urls_without_mutating(self) -> None:
        payload = {
            "model": "example/model",
            "prompt": "secret creative prompt",
            "input_references": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
                {"type": "image_url", "image_url": {"url": "https://example.invalid/public.png"}},
            ],
        }
        original = copy.deepcopy(payload)
        redacted = redact_payload(payload)

        prompt_hash = hashlib.sha256(payload["prompt"].encode("utf-8")).hexdigest()
        data_url = payload["input_references"][0]["image_url"]["url"]
        data_hash = hashlib.sha256(data_url.encode("utf-8")).hexdigest()
        self.assertEqual(redacted["prompt"], {"sha256": prompt_hash, "chars": 22})
        self.assertEqual(
            redacted["input_references"][0]["image_url"]["url"],
            {"data_url_sha256": data_hash, "chars": len(data_url)},
        )
        self.assertEqual(
            redacted["input_references"][1]["image_url"]["url"],
            {
                "url_sha256": hashlib.sha256(
                    "https://example.invalid/public.png".encode("utf-8")
                ).hexdigest(),
                "chars": len("https://example.invalid/public.png"),
            },
        )
        self.assertEqual(payload, original)

    def test_compact_metadata_is_stable_sorted_json(self) -> None:
        self.assertEqual(compact_metadata({"z": 1, "a": 2}), '{\n  "a": 2,\n  "z": 1\n}')


if __name__ == "__main__":
    unittest.main()
