import assert from "node:assert/strict";
import test from "node:test";

import { migrateLegacyGenerationWidgets } from "../web/migrations.js";

function widget(name, value, extra = {}) {
  return { name, value, ...extra };
}

test("migrates the removed image value without shifting later controls", () => {
  const node = {};
  let selectedModel = "default/image";
  const model = widget("model", selectedModel);
  Object.defineProperty(model, "value", {
    get: () => selectedModel,
    set: (value) => {
      selectedModel = value;
      node.widgets = [
        model,
        widget("prompt", ""),
        widget("quality", "provider default"),
        widget("strict_validation", true),
        widget("save_raw_artifacts", true),
        widget("reference_max_megapixels", 16),
        widget("request_timeout_seconds", 600),
        widget("rerun_nonce", 0),
      ];
    },
  });
  node.widgets = [
    model,
    widget("prompt", ""),
    widget("strict_validation", true),
    widget("save_raw_artifacts", true),
    widget("reference_max_megapixels", 16),
    widget("request_timeout_seconds", 600),
    widget("rerun_nonce", 0),
  ];
  const serialized = {
    widgets_values: [
      "alternate/image",
      "a lighthouse",
      "cinematic",
      false,
      true,
      false,
      12,
      900,
      4,
    ],
  };

  assert.equal(migrateLegacyGenerationWidgets(node, serialized), true);
  assert.deepEqual(serialized.widgets_values, [
    "alternate/image",
    "a lighthouse",
    "cinematic",
    true,
    false,
    12,
    900,
    4,
  ]);
});

test("does not modify a current workflow with the expected value count", () => {
  const node = {
    widgets: [
      widget("model", "video/model"),
      widget("prompt", ""),
      widget("strict_validation", true),
      widget("reference_max_megapixels", 12),
      widget("callback_url", ""),
    ],
  };
  const values = ["video/model", "waves", false, 8, ""];
  const serialized = { widgets_values: [...values] };

  assert.equal(migrateLegacyGenerationWidgets(node, serialized), false);
  assert.deepEqual(serialized.widgets_values, values);
});

test("does not modify a node while the legacy widget still exists", () => {
  const values = ["image/model", false, true];
  const serialized = { widgets_values: [...values] };
  const node = {
    widgets: [
      widget("model", "image/model"),
      widget("confirm_paid_generation", false),
      widget("strict_validation", true),
    ],
  };

  assert.equal(migrateLegacyGenerationWidgets(node, serialized), false);
  assert.deepEqual(serialized.widgets_values, values);
});
