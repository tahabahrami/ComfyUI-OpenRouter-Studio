from __future__ import annotations

import json
import unittest

from openrouter_studio.techniques import get_techniques, validate_techniques


class BuiltInTechniqueTests(unittest.TestCase):
    def test_catalogue_has_six_stable_unique_recipes(self) -> None:
        techniques = get_techniques()

        self.assertEqual(
            [technique["id"] for technique in techniques],
            [
                "product-photo",
                "character-sheet",
                "image-to-video",
                "first-last-frame-animation",
                "storyboard-frames",
                "social-variants",
            ],
        )
        self.assertEqual(len({technique["id"] for technique in techniques}), 6)

    def test_public_catalogue_is_json_safe_and_schema_valid(self) -> None:
        techniques = get_techniques()

        validate_techniques(techniques)
        encoded = json.dumps(techniques, allow_nan=False)

        self.assertIn("OpenRouterStudioImage", encoded)
        self.assertIn("OpenRouterStudioVideo", encoded)
        self.assertNotIn("api_key", encoded.lower())
        self.assertNotIn("secret", encoded.lower())

    def test_every_recipe_is_complete_and_instantiable(self) -> None:
        for technique in get_techniques():
            with self.subTest(technique=technique["id"]):
                self.assertTrue(technique["title"])
                self.assertTrue(technique["description"])
                self.assertTrue(technique["badge"])
                self.assertTrue(technique["category"])
                self.assertTrue(technique["required_inputs"])
                self.assertTrue(technique["defaults"]["settings"])
                self.assertTrue(technique["capability_tags"])
                self.assertTrue(technique["graph"]["nodes"])
                self.assertTrue(technique["graph"]["links"])
                self.assertTrue(technique["graph"]["outputs"])

                node_ids = {node["id"] for node in technique["graph"]["nodes"]}
                for node in technique["graph"]["nodes"]:
                    self.assertIn(
                        node["type"],
                        {"OpenRouterStudioImage", "OpenRouterStudioVideo"},
                    )
                    self.assertEqual(node["model"]["mode"], "auto")
                for link in technique["graph"]["links"]:
                    self.assertIn(link["to"]["node"], node_ids)
                for output in technique["graph"]["outputs"]:
                    self.assertIn(output["node"], node_ids)

    def test_callers_cannot_mutate_the_built_in_catalogue(self) -> None:
        first = get_techniques()
        first[0]["title"] = "Mutated"
        first[0]["capability_tags"].append("mutation")
        first[0]["graph"]["nodes"][0]["widgets"]["prompt"] = "Changed"
        first.append({"id": "injected"})

        second = get_techniques()

        self.assertEqual(second[0]["title"], "Product Photo Suite")
        self.assertNotIn("mutation", second[0]["capability_tags"])
        self.assertNotEqual(
            second[0]["graph"]["nodes"][0]["widgets"]["prompt"], "Changed"
        )
        self.assertEqual(len(second), 6)

    def test_validator_rejects_duplicate_ids_and_dangling_links(self) -> None:
        duplicate = get_techniques()
        duplicate[1]["id"] = duplicate[0]["id"]
        with self.assertRaisesRegex(ValueError, "duplicate technique id"):
            validate_techniques(duplicate)

        dangling = get_techniques()
        dangling[0]["graph"]["links"][0]["to"]["node"] = "missing_node"
        with self.assertRaisesRegex(ValueError, "unknown target node"):
            validate_techniques(dangling)


if __name__ == "__main__":
    unittest.main()
