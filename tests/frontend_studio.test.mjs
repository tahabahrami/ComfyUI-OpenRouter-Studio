import assert from "node:assert/strict";
import test from "node:test";

import {
  collectPromptClosure,
  imagePromptPreflightError,
  itemsInSelectionOrder,
  normalizeWidgetAssignment,
  referenceDispatchPresentation,
  referencePromptAnalysis,
  referenceRoleInstruction,
  referenceRoleOptions,
  referenceToken,
  reorderSelection,
  videoReferencePlan,
} from "../web/studio_logic.js";

test("imagePromptPreflightError explains why references need instructions", () => {
  assert.match(imagePromptPreflightError("  "), /Image prompt required/);
  assert.match(
    imagePromptPreflightError(""),
    /Reference images.*do not replace the prompt/,
  );
  assert.equal(
    imagePromptPreflightError("Use the first image as subject."),
    "",
  );
});

test("collectPromptClosure keeps only a Studio output and its dependencies", () => {
  const output = {
    1: { class_type: "OpenRouterStudioAsset", inputs: { asset_id: "asset" } },
    2: {
      class_type: "OpenRouterStudioImage",
      inputs: { reference: ["1", 0], prompt: "frame" },
    },
    3: { class_type: "PreviewImage", inputs: { images: ["2", 0] } },
    90: { class_type: "UnrelatedPaidNode", inputs: { prompt: "do not run" } },
    91: { class_type: "PreviewImage", inputs: { images: ["90", 0] } },
  };

  assert.deepEqual(Object.keys(collectPromptClosure(output, [3])), [
    "1",
    "2",
    "3",
  ]);
});

test("collectPromptClosure supports multiple recipe outputs without treating widget arrays as links", () => {
  const output = {
    1: {
      class_type: "Generator",
      inputs: { provider_tags: { __value__: ["a", "b"] } },
    },
    2: { class_type: "PreviewImage", inputs: { images: [1, 0] } },
    3: { class_type: "Generator", inputs: {} },
    4: { class_type: "PreviewImage", inputs: { images: ["3", 0] } },
  };

  assert.deepEqual(Object.keys(collectPromptClosure(output, ["2", "4"])), [
    "1",
    "2",
    "3",
    "4",
  ]);
});

test("normalizeWidgetAssignment preserves combo types and parses booleans", () => {
  assert.deepEqual(normalizeWidgetAssignment("5", 4, [4, 5, 6]), {
    supported: true,
    value: 5,
  });
  assert.deepEqual(normalizeWidgetAssignment("false", true), {
    supported: true,
    value: false,
  });
  assert.equal(
    normalizeWidgetAssignment("4K", "720p", ["720p", "1080p"]).supported,
    false,
  );
});

test("itemsInSelectionOrder keeps the user's reference order", () => {
  const assets = [
    { asset_id: "style", name: "Style" },
    { asset_id: "subject", name: "Subject" },
    { asset_id: "stale", name: "Stale" },
  ];
  const selected = new Set(["subject", "missing", "style"]);

  assert.deepEqual(
    itemsInSelectionOrder(assets, selected, (asset) => asset.asset_id).map(
      (asset) => asset.asset_id,
    ),
    ["subject", "style"],
  );
});

test("referencePromptAnalysis separates exact shortcuts, guided wording, and context", () => {
  const analysis = referencePromptAnalysis(
    "Keep @IMAGE_REF1 as the subject and use the second reference image for lighting.",
    3,
    "image",
  );
  assert.deepEqual(
    analysis.rows.map((row) => row.kind),
    ["explicit", "guided", "context"],
  );
  assert.equal(analysis.error, "");
  assert.equal(referenceToken(2), "@image_ref2");
});

test("referencePromptAnalysis does not confuse ref1 with ref10 and blocks broken shortcuts", () => {
  const analysis = referencePromptAnalysis("Use @image_ref10.", 2, "image");
  assert.deepEqual(
    analysis.rows.map((row) => row.kind),
    ["context", "context"],
  );
  assert.deepEqual(analysis.invalidMentions, ["@image_ref10"]);
  assert.match(analysis.error, /does not match/);
  assert.match(
    referencePromptAnalysis("Use @image_ref1.", 1, "video").error,
    /image-only/,
  );
});

test("reference roles produce visible provider instructions and media-specific choices", () => {
  assert.equal(
    referenceRoleInstruction("image", 2, "style"),
    "Use @image_ref2 as the visual style reference.",
  );
  assert.equal(
    referenceRoleInstruction("video", 1, "character"),
    "Use Reference 1 as the character and identity reference.",
  );
  assert.equal(referenceRoleInstruction("image", 1, "auto"), "");
  assert.ok(
    referenceRoleOptions("video").some(
      (option) => option.value === "last_frame",
    ),
  );
});

test("video reference routing never mixes strict frame and guidance modes", () => {
  assert.deepEqual(videoReferencePlan(["auto", "style"]), {
    mode: "guidance",
    targets: ["reference_images", "reference_images"],
    error: "",
  });
  assert.deepEqual(videoReferencePlan(["first_frame", "last_frame"]), {
    mode: "frames",
    targets: ["first_frame", "last_frame"],
    error: "",
  });
  assert.match(
    videoReferencePlan(["first_frame", "style"]).error,
    /cannot be mixed/,
  );
  assert.match(
    videoReferencePlan(["first_frame", "first_frame"]).error,
    /only one first frame/,
  );
  assert.match(
    videoReferencePlan(["last_frame"]).error,
    /requires a first frame/,
  );
  assert.match(
    videoReferencePlan(["auto", "style"], "first-frame").error,
    /one image/,
  );
  assert.deepEqual(videoReferencePlan(["auto", "auto"], "first-last"), {
    mode: "frames",
    targets: ["first_frame", "last_frame"],
    error: "",
  });
});

test("reorderSelection is stable and keyboard friendly", () => {
  assert.deepEqual(reorderSelection(["a", "b", "c"], 2, 0), ["c", "a", "b"]);
  assert.deepEqual(reorderSelection(["a", "b"], 0, 9), ["a", "b"]);
});

test("referenceDispatchPresentation never overclaims an ambiguous submission", () => {
  assert.deepEqual(
    referenceDispatchPresentation("submission_unknown", {
      submission_evidence: "outcome_unknown",
    }),
    {
      state: "unknown",
      label: "Provider response unknown",
      detail: "Check OpenRouter activity before retrying.",
    },
  );
  assert.equal(
    referenceDispatchPresentation("completed", {
      submission_evidence: "provider_responded",
    }).label,
    "OpenRouter responded",
  );
});
