/** Pure helpers shared by the Studio browser UI and its Node test suite. */

export function imagePromptPreflightError(prompt) {
  if (String(prompt ?? "").trim()) return "";
  return (
    "Image prompt required. Add an instruction describing what to create or change. " +
    "Reference images are visual context and do not replace the prompt."
  );
}

export function normalizeWidgetAssignment(value, currentValue, choices = []) {
  let normalized = value;
  if (typeof currentValue === "boolean") {
    if (typeof value === "string")
      normalized = value.trim().toLowerCase() === "true";
    else normalized = Boolean(value);
  } else if (typeof currentValue === "number" && value !== "") {
    const numeric = Number(value);
    if (Number.isFinite(numeric)) normalized = numeric;
  }

  if (Array.isArray(choices) && choices.length) {
    const matched = choices.find(
      (choice) => String(choice) === String(normalized),
    );
    if (matched === undefined) return { supported: false, value: currentValue };
    normalized = matched;
  }
  return { supported: true, value: normalized };
}

export function collectPromptClosure(output, targetIds) {
  const prompt = output && typeof output === "object" ? output : {};
  const pending = [...new Set((targetIds ?? []).map(String))];
  const included = new Set();

  while (pending.length) {
    const id = pending.pop();
    if (included.has(id) || !Object.hasOwn(prompt, id)) continue;
    included.add(id);
    const inputs = prompt[id]?.inputs;
    if (!inputs || typeof inputs !== "object") continue;
    for (const value of Object.values(inputs)) {
      if (!Array.isArray(value) || value.length !== 2) continue;
      const sourceId = String(value[0]);
      if (Object.hasOwn(prompt, sourceId) && !included.has(sourceId))
        pending.push(sourceId);
    }
  }

  return Object.fromEntries(
    Object.entries(prompt).filter(([id]) => included.has(String(id))),
  );
}

export function itemsInSelectionOrder(items, selectedIds, getId) {
  const idFor =
    typeof getId === "function" ? getId : (item) => item?.id ?? item?.asset_id;
  const byId = new Map(
    (items ?? []).map((item) => [String(idFor(item) ?? ""), item]),
  );
  return [...(selectedIds ?? [])]
    .map((id) => byId.get(String(id)))
    .filter(Boolean);
}

const REFERENCE_ORDINALS = [
  "",
  "first",
  "second",
  "third",
  "fourth",
  "fifth",
  "sixth",
  "seventh",
  "eighth",
  "ninth",
  "tenth",
  "eleventh",
  "twelfth",
  "thirteenth",
  "fourteenth",
  "fifteenth",
  "sixteenth",
];

export function referenceToken(index) {
  return `@image_ref${Math.max(1, Number(index) || 1)}`;
}

function naturalReferencePattern(index) {
  const number = Math.max(1, Number(index) || 1);
  const ordinal = REFERENCE_ORDINALS[number];
  const ordinalPattern = ordinal
    ? `${ordinal}\\s+(?:reference\\s+)?(?:image|frame)`
    : "(?!)";
  return new RegExp(
    `(?:${ordinalPattern}|reference\\s+(?:image|frame)?\\s*#?${number}\\b)`,
    "i",
  );
}

export function referencePromptAnalysis(prompt, count, media = "image") {
  const text = String(prompt ?? "");
  const total = Math.max(0, Number(count) || 0);
  const kind = String(media).toLowerCase() === "video" ? "video" : "image";
  const tokenPattern = /(?<![\w@])@image_ref(\d+)\b/gi;
  const tokenIndexes = [...text.matchAll(tokenPattern)].map((match) =>
    Number(match[1]),
  );
  const invalidMentions = [
    ...new Set(
      tokenIndexes
        .filter((index) => kind !== "image" || index < 1 || index > total)
        .map((index) => `@image_ref${index}`),
    ),
  ];
  const rows = Array.from({ length: total }, (_, offset) => {
    const index = offset + 1;
    const explicit =
      kind === "image" && tokenIndexes.some((value) => value === index);
    const guided = naturalReferencePattern(index).test(text);
    return {
      index,
      token: referenceToken(index),
      kind: explicit ? "explicit" : guided ? "guided" : "context",
      label: explicit
        ? "Explicitly mentioned"
        : guided
          ? "Prompt-guided"
          : "Context only",
    };
  });
  let error = "";
  if (invalidMentions.length) {
    error =
      kind === "video"
        ? `${invalidMentions.join(", ")} is an image-only Studio shortcut. Use ordinary wording such as “Reference 1” for video.`
        : `${invalidMentions.join(", ")} does not match an attached unique reference. Connect that image or update the prompt.`;
  }
  return { rows, invalidMentions, error };
}

export function referenceRoleOptions(media = "image") {
  if (String(media).toLowerCase() === "video") {
    return [
      { value: "auto", label: "Auto / general context" },
      { value: "first_frame", label: "First frame" },
      { value: "last_frame", label: "Last frame" },
      { value: "character", label: "Character / identity" },
      { value: "style", label: "Style" },
      { value: "context", label: "General reference" },
    ];
  }
  return [
    { value: "auto", label: "Auto / visual context" },
    { value: "subject", label: "Subject / identity" },
    { value: "style", label: "Style" },
    { value: "composition", label: "Composition" },
    { value: "lighting", label: "Lighting / palette" },
    { value: "product", label: "Product / logo" },
    { value: "context", label: "Other context" },
  ];
}

export function referenceRoleInstruction(media, index, role) {
  const normalized = String(role ?? "auto");
  if (
    normalized === "auto" ||
    ["first_frame", "last_frame"].includes(normalized)
  )
    return "";
  const descriptions = {
    subject: "the subject and identity reference",
    character: "the character and identity reference",
    style: "the visual style reference",
    composition: "the composition and framing reference",
    lighting: "the lighting and color-palette reference",
    product: "the exact product and logo reference",
    context: "general visual context",
  };
  const description = descriptions[normalized];
  if (!description) return "";
  const reference =
    String(media).toLowerCase() === "image"
      ? referenceToken(index)
      : `Reference ${Math.max(1, Number(index) || 1)}`;
  return `Use ${reference} as ${description}.`;
}

export function videoReferencePlan(roles, techniqueMode = "") {
  const values = [...(roles ?? [])].map((role) => String(role || "auto"));
  const mode = String(techniqueMode || "").toLowerCase();
  if (!values.length) return { mode: "none", targets: [], error: "" };

  if (mode === "first-frame") {
    return values.length === 1
      ? { mode: "frames", targets: ["first_frame"], error: "" }
      : {
          mode: "invalid",
          targets: [],
          error:
            "First-frame video recipes accept one image. Remove the extra references or use general reference roles instead.",
        };
  }
  if (mode === "first-last") {
    return values.length === 2
      ? {
          mode: "frames",
          targets: ["first_frame", "last_frame"],
          error: "",
        }
      : {
          mode: "invalid",
          targets: [],
          error:
            "First-to-last video recipes require exactly two images: one first frame and one last frame.",
        };
  }

  const firstCount = values.filter((role) => role === "first_frame").length;
  const lastCount = values.filter((role) => role === "last_frame").length;
  const frameCount = firstCount + lastCount;
  if (firstCount > 1 || lastCount > 1) {
    return {
      mode: "invalid",
      targets: [],
      error:
        "A video request can have only one first frame and one last frame. Change the duplicate frame role.",
    };
  }
  if (lastCount && !firstCount) {
    return {
      mode: "invalid",
      targets: [],
      error:
        "A last frame requires a first frame. Add a First frame reference or change this role to Auto/general guidance.",
    };
  }
  if (frameCount && frameCount !== values.length) {
    return {
      mode: "invalid",
      targets: [],
      error:
        "First/last-frame roles cannot be mixed with general guidance references in one strict video request. Use only frame roles, or set every reference to Auto/general guidance.",
    };
  }
  if (frameCount) {
    return {
      mode: "frames",
      targets: values.map((role) =>
        role === "last_frame" ? "last_frame" : "first_frame",
      ),
      error: "",
    };
  }
  return {
    mode: "guidance",
    targets: values.map(() => "reference_images"),
    error: "",
  };
}

export function reorderSelection(selectedIds, fromIndex, toIndex) {
  const values = [...(selectedIds ?? [])].map(String);
  const from = Number(fromIndex);
  const to = Number(toIndex);
  if (
    !Number.isInteger(from) ||
    !Number.isInteger(to) ||
    from < 0 ||
    from >= values.length ||
    to < 0 ||
    to >= values.length ||
    from === to
  )
    return values;
  const [moved] = values.splice(from, 1);
  values.splice(to, 0, moved);
  return values;
}

export function referenceDispatchPresentation(status, summary = {}) {
  const value = String(status ?? "").toLowerCase();
  const evidence = String(summary?.submission_evidence ?? "unknown");
  if (value === "submission_unknown" || evidence === "outcome_unknown")
    return {
      state: "unknown",
      label: "Provider response unknown",
      detail: "Check OpenRouter activity before retrying.",
    };
  if (["failed", "cancelled", "expired"].includes(value))
    return {
      state: "error",
      label: "Generation failed",
      detail:
        evidence === "provider_responded"
          ? "OpenRouter returned a definitive response."
          : "No completed provider result was recorded.",
    };
  if (["completed", "completed_decode_failed"].includes(value))
    return {
      state: value === "completed" ? "done" : "warning",
      label: "OpenRouter responded",
      detail:
        value === "completed"
          ? "A completed local result was recorded."
          : "The response arrived, but its output could not be decoded locally.",
    };
  if (evidence === "provider_responded")
    return {
      state: "active",
      label: "OpenRouter accepted the job",
      detail: "The provider job is still active.",
    };
  if (evidence === "dispatch_started" || value === "submitting")
    return {
      state: "active",
      label: "Submission started",
      detail: "A definitive provider response is not recorded yet.",
    };
  return {
    state: "idle",
    label: "Not submitted yet",
    detail: "References are still local to this ComfyUI workflow.",
  };
}
