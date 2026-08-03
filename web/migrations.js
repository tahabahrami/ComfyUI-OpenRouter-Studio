export const LEGACY_GENERATION_NODE_IDS = new Set([
  "OpenRouterStudioImage",
  "OpenRouterStudioVideo",
]);

function serializableWidgets(node) {
  return (node?.widgets ?? []).filter((widget) => widget.serialize !== false);
}

export function migrateLegacyGenerationWidgets(node, serialized) {
  const values = serialized?.widgets_values;
  if (!Array.isArray(values)) return false;

  // Leave the old schema alone if an older backend or another extension still
  // exposes its removed run-control widget.
  if (
    (node?.widgets ?? []).some(
      (widget) => widget.name === "confirm_paid_generation",
    )
  ) {
    return false;
  }

  // The V3 dynamic combo changes the number of widgets per model. Apply the
  // saved model first so the current widget list matches the saved panel.
  let widgets = serializableWidgets(node);
  const modelIndex = widgets.findIndex((widget) => widget.name === "model");
  const modelWidget = widgets[modelIndex];
  const savedModel = values[modelIndex];
  if (
    modelWidget &&
    typeof savedModel === "string" &&
    modelWidget.value !== savedModel
  ) {
    modelWidget.value = savedModel;
  }

  widgets = serializableWidgets(node);
  const removedValueIndex = widgets.findIndex(
    (widget) => widget.name === "strict_validation",
  );
  const looksLikeVersion010 =
    removedValueIndex >= 0 &&
    values.length === widgets.length + 1 &&
    typeof values[removedValueIndex] === "boolean" &&
    typeof values[removedValueIndex + 1] === "boolean";
  if (!looksLikeVersion010) return false;

  serialized.widgets_values = [
    ...values.slice(0, removedValueIndex),
    ...values.slice(removedValueIndex + 1),
  ];
  return true;
}
