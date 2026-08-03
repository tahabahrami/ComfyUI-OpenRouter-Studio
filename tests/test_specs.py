from __future__ import annotations

import unittest

from openrouter_studio.specs import (
    DEFAULT_SENTINEL,
    build_provider_payload,
    parse_provider_json,
    parse_special_values,
    special_input_id,
)


class SpecialParameterTests(unittest.TestCase):
    def test_special_input_ids_are_widget_safe(self) -> None:
        self.assertEqual(special_input_id("cachedContent"), "special__cachedContent")
        self.assertEqual(special_input_id("vendor.option-name"), "special__vendor_option_name")

    def test_friendly_values_parse_all_major_control_kinds(self) -> None:
        config = {
            special_input_id("aigc_watermark"): "false",
            special_input_id("negative_prompt"): "  no blur  ",
            special_input_id("contentModeration"): "low",
            special_input_id("conditioningScale"): "1.25",
            special_input_id("keyframes"): '[{"timestamp": 0}]',
            special_input_id("quality"): "cinematic",
            special_input_id("cfg_scale"): 0.65,
            special_input_id("steps"): 24,
        }
        allowed = [
            "aigc_watermark",
            "negative_prompt",
            "contentModeration",
            "conditioningScale",
            "keyframes",
            "quality",
            "cfg_scale",
            "steps",
        ]

        parsed = parse_special_values(config, allowed)

        self.assertIs(parsed["aigc_watermark"], False)
        self.assertEqual(parsed["negative_prompt"], "no blur")
        self.assertEqual(parsed["contentModeration"], {"publicFigureThreshold": "low"})
        self.assertEqual(parsed["conditioningScale"], 1.25)
        self.assertEqual(parsed["keyframes"], [{"timestamp": 0}])
        self.assertEqual(parsed["quality"], "cinematic")
        self.assertEqual(parsed["cfg_scale"], 0.65)
        self.assertEqual(parsed["steps"], 24)

    def test_sentinels_and_blank_values_are_omitted(self) -> None:
        config = {
            special_input_id("watermark"): DEFAULT_SENTINEL,
            special_input_id("cfg_scale"): -1.0,
            special_input_id("steps"): 0,
            special_input_id("req_key"): "   ",
        }
        parsed = parse_special_values(config, ["watermark", "cfg_scale", "steps", "req_key"])
        self.assertEqual(parsed, {})

    def test_invalid_number_and_json_values_fail_closed(self) -> None:
        with self.assertRaisesRegex(ValueError, "must be numeric"):
            parse_special_values(
                {special_input_id("conditioningScale"): "true"},
                ["conditioningScale"],
            )
        with self.assertRaisesRegex(ValueError, "must be valid JSON"):
            parse_special_values(
                {special_input_id("keyframes"): "[invalid"},
                ["keyframes"],
            )
        with self.assertRaisesRegex(ValueError, "must be a scalar"):
            parse_special_values(
                {special_input_id("quality"): '{"not": "scalar"}'},
                ["quality"],
            )

    def test_provider_json_requires_an_object(self) -> None:
        self.assertEqual(parse_provider_json(""), {})
        self.assertEqual(parse_provider_json('{"req_key": "abc"}'), {"req_key": "abc"})
        with self.assertRaisesRegex(ValueError, "invalid JSON"):
            parse_provider_json("{")
        with self.assertRaisesRegex(ValueError, "JSON object"):
            parse_provider_json("[]")


class ProviderPayloadTests(unittest.TestCase):
    def test_image_options_are_nested_directly_under_provider_slug(self) -> None:
        payload = build_provider_payload(
            media_type="image",
            provider_tag="fal-ai",
            allowed=["steps", "guidance"],
            friendly_values={"steps": 28},
            raw_json={"guidance": 4.5},
            strict=True,
        )

        self.assertEqual(
            payload,
            {"options": {"fal-ai": {"guidance": 4.5, "steps": 28}}},
        )
        assert payload is not None
        self.assertNotIn("parameters", payload["options"]["fal-ai"])

    def test_video_options_are_nested_under_parameters(self) -> None:
        payload = build_provider_payload(
            media_type="video",
            provider_tag="seed",
            allowed=["watermark", "req_key"],
            friendly_values={"watermark": False},
            raw_json={"req_key": "seedance-production"},
            strict=True,
        )

        self.assertEqual(
            payload,
            {
                "options": {
                    "seed": {
                        "parameters": {
                            "req_key": "seedance-production",
                            "watermark": False,
                        }
                    }
                }
            },
        )

    def test_full_provider_shape_preserves_routing_and_merges_friendly_values(self) -> None:
        raw = {
            "only": ["seed"],
            "allow_fallbacks": False,
            "options": {"seed": {"parameters": {"req_key": "locked"}}},
        }
        payload = build_provider_payload(
            media_type="video",
            provider_tag="seed",
            allowed=["watermark", "req_key"],
            friendly_values={"watermark": True},
            raw_json=raw,
            strict=True,
        )

        assert payload is not None
        self.assertEqual(payload["only"], ["seed"])
        self.assertFalse(payload["allow_fallbacks"])
        self.assertEqual(
            payload["options"]["seed"]["parameters"],
            {"req_key": "locked", "watermark": True},
        )
        self.assertEqual(raw["options"]["seed"]["parameters"], {"req_key": "locked"})

    def test_friendly_values_override_same_raw_key(self) -> None:
        payload = build_provider_payload(
            media_type="video",
            provider_tag="minimax",
            allowed=["aigc_watermark"],
            friendly_values={"aigc_watermark": False},
            raw_json={"aigc_watermark": True},
            strict=True,
        )

        assert payload is not None
        self.assertIs(
            payload["options"]["minimax"]["parameters"]["aigc_watermark"],
            False,
        )

    def test_strict_allowlist_rejects_unknown_flat_and_full_shape_keys(self) -> None:
        with self.assertRaisesRegex(ValueError, "not allowlisted.*surprise"):
            build_provider_payload(
                media_type="video",
                provider_tag="seed",
                allowed=["watermark", "req_key"],
                friendly_values={},
                raw_json={"surprise": 1},
                strict=True,
            )
        with self.assertRaisesRegex(ValueError, "not allowlisted.*surprise"):
            build_provider_payload(
                media_type="video",
                provider_tag="seed",
                allowed=["watermark", "req_key"],
                friendly_values={},
                raw_json={"options": {"seed": {"parameters": {"surprise": 1}}}},
                strict=True,
            )

    def test_non_strict_mode_keeps_new_provider_keys(self) -> None:
        payload = build_provider_payload(
            media_type="image",
            provider_tag="new-provider",
            allowed=[],
            friendly_values={},
            raw_json={"newly_announced_option": {"value": 1}},
            strict=False,
        )

        self.assertEqual(
            payload,
            {"options": {"new-provider": {"newly_announced_option": {"value": 1}}}},
        )

    def test_options_without_resolved_provider_slug_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "no provider tag"):
            build_provider_payload(
                media_type="video",
                provider_tag=" ",
                allowed=["watermark"],
                friendly_values={"watermark": True},
                raw_json={},
                strict=True,
            )


if __name__ == "__main__":
    unittest.main()
