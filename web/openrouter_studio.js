import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import {
  LEGACY_GENERATION_NODE_IDS,
  migrateLegacyGenerationWidgets,
} from "./migrations.js";
import { imagePromptPreflightError } from "./studio_logic.js";

const EXTENSION_NAME = "OpenRouterStudio.Interface";
const API_ROOT = "/openrouter_studio";
const OPENROUTER_KEYS_URL = "https://openrouter.ai/settings/keys";
const SETUP_DIALOG_ID = "openrouter-studio-setup-dialog";
const SETUP_LAUNCHER_ID = "openrouter-studio-setup-launcher";
const SETUP_STYLE_ID = "openrouter-studio-setup-styles";
const SETUP_HEADER = { "X-OpenRouter-Studio-Setup": "1" };

const studioState = {
  status: null,
  statusPromise: null,
  refreshing: false,
  setupAutoShown: false,
  setupSaving: false,
};

function studioNodeId(node) {
  return String(
    node?.comfyClass ??
      node?.type ??
      node?.constructor?.comfyClass ??
      node?.constructor?.nodeData?.name ??
      "",
  );
}

function isStudioNode(node) {
  const nodeId = studioNodeId(node);
  const category = String(node?.constructor?.nodeData?.category ?? "");
  return (
    nodeId.startsWith("OpenRouterStudio") ||
    category.startsWith("OpenRouter Studio")
  );
}

function hasConnectedOutput(node) {
  return (node?.outputs ?? []).some(
    (output) =>
      (Array.isArray(output?.links) &&
        output.links.some((link) => link != null)) ||
      output?.link != null,
  );
}

function attachImagePromptGuard(node, widget) {
  if (
    studioNodeId(node) !== "OpenRouterStudioImage" ||
    String(widget?.name) !== "model.prompt" ||
    widget.__openRouterStudioPromptGuard
  )
    return;
  widget.__openRouterStudioPromptGuard = true;
  const previousBeforeQueued = widget.beforeQueued;
  widget.beforeQueued = function beforeQueuedOpenRouterImage(context) {
    previousBeforeQueued?.apply(this, arguments);
    if (
      context?.isPartialExecution ||
      Number(node?.mode ?? 0) !== 0 ||
      !hasConnectedOutput(node)
    )
      return;
    const error = imagePromptPreflightError(this.value);
    if (!error) return;
    try {
      app?.canvas?.selectNode?.(node, false);
      app?.canvas?.centerOnNode?.(node);
      node?.setDirtyCanvas?.(true, true);
    } catch {
      // Selection is only a visual aid; the actionable error still blocks submission.
    }
    throw new Error(error);
  };
}

async function readJson(response) {
  let body;
  try {
    body = await response.json();
  } catch {
    body = {};
  }
  if (!response.ok || body?.ok === false) {
    const error = new Error(
      body?.error || `${response.status} ${response.statusText}`,
    );
    error.status = response.status;
    error.body = body;
    throw error;
  }
  return body;
}

function graphNodes() {
  const nodes = app?.graph?._nodes ?? app?.rootGraph?._nodes ?? [];
  return Array.isArray(nodes) ? nodes : [];
}

function redrawStudioNodes() {
  for (const node of graphNodes()) {
    if (isStudioNode(node)) node.setDirtyCanvas?.(true, true);
  }
}

async function fetchStudioStatus({ force = false } = {}) {
  if (studioState.status && !force) return studioState.status;
  if (studioState.statusPromise) return studioState.statusPromise;
  studioState.statusPromise = api
    .fetchApi(`${API_ROOT}/status`, { cache: "no-store" })
    .then(readJson)
    .catch((error) => ({ ok: false, error: error.message }))
    .then((status) => {
      studioState.status = status;
      studioState.statusPromise = null;
      redrawStudioNodes();
      syncSetupLauncher();
      return status;
    });
  return studioState.statusPromise;
}

function statusPresentation() {
  const status = studioState.status;
  if (!status)
    return { label: "OR · checking", fill: "#455a64", text: "#ffffff" };
  if (status.ok === false) {
    return { label: "OR · unavailable", fill: "#9a3412", text: "#fff7ed" };
  }
  if (!status.credentials?.configured) {
    return { label: "OR · key needed", fill: "#a16207", text: "#fffbeb" };
  }
  if (!status.catalog?.available) {
    return { label: "OR · offline", fill: "#475569", text: "#f8fafc" };
  }
  return { label: "OR · ready", fill: "#047857", text: "#ecfdf5" };
}

function roundedRect(ctx, x, y, width, height, radius) {
  const r = Math.min(radius, height / 2, width / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + width, y, x + width, y + height, r);
  ctx.arcTo(x + width, y + height, x, y + height, r);
  ctx.arcTo(x, y + height, x, y, r);
  ctx.arcTo(x, y, x + width, y, r);
  ctx.closePath();
}

function friendlyWidgetLabel(name) {
  const raw = String(name ?? "")
    .split(".")
    .at(-1);
  if (!raw) return "";
  if (raw.startsWith("special__")) {
    return `provider · ${raw.slice("special__".length).replaceAll("_", " ")}`;
  }
  const exact = {
    provider_options_json: "provider options · JSON",
    remote_references_json: "remote references · JSON",
    strict_validation: "strict validation",
    save_raw_artifacts: "save raw artifacts",
    reference_max_megapixels: "reference max megapixels",
    request_timeout_seconds: "request timeout · seconds",
    poll_interval_seconds: "poll interval · seconds",
    poll_timeout_seconds: "poll timeout · seconds",
    rerun_nonce: "intentional rerun nonce",
    studio_reference_manifest: "Studio reference history · local only",
  };
  return exact[raw] ?? raw.replaceAll("_", " ");
}

function polishStudioWidgets(node) {
  for (const widget of node?.widgets ?? []) {
    const label = friendlyWidgetLabel(widget?.name);
    if (label) widget.label = label;
    attachImagePromptGuard(node, widget);
  }
  if (Array.isArray(node?.size)) node.size[0] = Math.max(node.size[0], 380);
  node?.setDirtyCanvas?.(true, true);
}

function scheduleWidgetPolish(node) {
  requestAnimationFrame(() => polishStudioWidgets(node));
}

function attachStatusBadge(node) {
  if (!node || node.__openRouterStudioBadge) return;
  node.__openRouterStudioBadge = true;
  node.color ??= "#123044";
  node.bgcolor ??= "#111c27";
  scheduleWidgetPolish(node);

  const previousWidgetChanged = node.onWidgetChanged;
  node.onWidgetChanged = function onOpenRouterStudioWidgetChanged() {
    const result = previousWidgetChanged?.apply(this, arguments);
    scheduleWidgetPolish(this);
    return result;
  };

  const previousConfigure = node.onConfigure;
  node.onConfigure = function onOpenRouterStudioConfigure() {
    const result = previousConfigure?.apply(this, arguments);
    scheduleWidgetPolish(this);
    return result;
  };

  const previousDraw = node.onDrawForeground;
  node.onDrawForeground = function onDrawOpenRouterStudioForeground(ctx) {
    previousDraw?.apply(this, arguments);
    if (this.flags?.collapsed || !ctx) return;

    const presentation = statusPresentation();
    ctx.save();
    ctx.font = "600 10px Inter, ui-sans-serif, system-ui, sans-serif";
    const width = Math.ceil(ctx.measureText(presentation.label).width) + 16;
    const x = Math.max(6, Number(this.size?.[0] ?? 220) - width - 8);
    const y = -23;
    roundedRect(ctx, x, y, width, 17, 8);
    ctx.fillStyle = presentation.fill;
    ctx.fill();
    ctx.fillStyle = presentation.text;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(presentation.label, x + width / 2, y + 8.5);
    ctx.restore();
  };
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function showDialog(title, detail) {
  const plainText = `${title}\n\n${detail}`;
  if (app?.ui?.dialog?.show) {
    const safeTitle = escapeHtml(title);
    const safeDetail = escapeHtml(detail).replaceAll("\n", "<br>");
    app.ui.dialog.show(`<strong>${safeTitle}</strong><p>${safeDetail}</p>`);
  } else window.alert(plainText);
}

function isLoopbackBrowser() {
  const host = String(window.location.hostname ?? "")
    .replace(/^\[/, "")
    .replace(/\]$/, "")
    .toLowerCase();
  return host === "localhost" || host === "127.0.0.1" || host === "::1";
}

function injectSetupStyles() {
  if (document.getElementById(SETUP_STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = SETUP_STYLE_ID;
  style.textContent = `
    .ors-setup {
      --ors-ink: #f5f4ef;
      --ors-muted: #b8bec8;
      --ors-surface: #111821;
      --ors-surface-raised: #18232d;
      --ors-line: rgba(255, 255, 255, 0.13);
      --ors-accent: #f4b942;
      --ors-accent-ink: #241704;
      --ors-good: #53d39a;
      --ors-danger: #ff9b8e;
      --ors-focus: #8ed7ff;
      --ors-shadow: rgba(0, 0, 0, 0.48);
      position: fixed;
      inset: 0;
      z-index: 100000;
      display: grid;
      place-items: center;
      padding: 24px;
      color: var(--ors-ink);
      background:
        radial-gradient(circle at 18% 12%, rgba(33, 155, 184, 0.18), transparent 38%),
        rgba(4, 8, 13, 0.74);
      backdrop-filter: blur(14px);
      font-family: "Avenir Next", "Segoe UI", system-ui, sans-serif;
    }
    .ors-setup__card {
      position: relative;
      display: grid;
      grid-template-columns: minmax(245px, 0.82fr) minmax(320px, 1.18fr);
      width: min(790px, 100%);
      max-height: min(760px, calc(100vh - 48px));
      overflow: auto;
      border: 1px solid var(--ors-line);
      border-radius: 26px;
      background: var(--ors-surface);
      box-shadow: 0 30px 90px var(--ors-shadow);
    }
    .ors-setup__story {
      position: relative;
      overflow: hidden;
      padding: 42px 34px;
      border-right: 1px solid var(--ors-line);
      background:
        linear-gradient(145deg, rgba(244, 185, 66, 0.11), transparent 45%),
        repeating-linear-gradient(135deg, transparent 0 28px, rgba(255, 255, 255, 0.025) 28px 29px),
        #0c131b;
    }
    .ors-setup__story::after {
      content: "";
      position: absolute;
      right: -52px;
      bottom: -62px;
      width: 210px;
      height: 210px;
      border: 1px solid rgba(244, 185, 66, 0.28);
      border-radius: 54px;
      transform: rotate(28deg);
      pointer-events: none;
    }
    .ors-setup__eyebrow {
      margin: 0 0 16px;
      color: var(--ors-accent);
      font: 700 11px/1.2 ui-monospace, "SFMono-Regular", Consolas, monospace;
      letter-spacing: 0.15em;
      text-transform: uppercase;
    }
    .ors-setup h2 {
      max-width: 10ch;
      margin: 0;
      color: var(--ors-ink);
      font: 600 clamp(32px, 5vw, 50px)/0.96 "Iowan Old Style", "Palatino Linotype", Georgia, serif;
      letter-spacing: -0.035em;
    }
    .ors-setup__lede {
      max-width: 29ch;
      margin: 19px 0 30px;
      color: var(--ors-muted);
      font-size: 14px;
      line-height: 1.6;
    }
    .ors-setup__steps {
      display: grid;
      gap: 18px;
      margin: 0;
      padding: 0;
      list-style: none;
      counter-reset: ors-step;
    }
    .ors-setup__steps li {
      position: relative;
      min-height: 34px;
      padding-left: 46px;
      color: var(--ors-muted);
      font-size: 13px;
      line-height: 1.35;
      counter-increment: ors-step;
    }
    .ors-setup__steps li::before {
      content: counter(ors-step);
      position: absolute;
      left: 0;
      top: -4px;
      display: grid;
      width: 32px;
      height: 32px;
      place-items: center;
      border: 1px solid var(--ors-line);
      border-radius: 10px;
      color: var(--ors-ink);
      background: var(--ors-surface-raised);
      font: 700 12px/1 ui-monospace, monospace;
    }
    .ors-setup__steps strong { display: block; color: var(--ors-ink); font-weight: 650; }
    .ors-setup__main { display: grid; align-content: center; min-height: 480px; padding: 58px 52px 48px; }
    .ors-setup__close {
      position: absolute;
      top: 14px;
      right: 14px;
      z-index: 2;
      width: 44px;
      height: 44px;
      border: 0;
      border-radius: 50%;
      color: var(--ors-muted);
      background: transparent;
      font-size: 25px;
      cursor: pointer;
    }
    .ors-setup__close:hover { color: var(--ors-ink); background: rgba(255, 255, 255, 0.07); }
    .ors-setup__kicker {
      margin: 0 0 9px;
      color: var(--ors-accent);
      font: 700 11px/1.2 ui-monospace, monospace;
      letter-spacing: 0.12em;
      text-transform: uppercase;
    }
    .ors-setup h3 {
      margin: 0 0 10px;
      color: var(--ors-ink);
      font: 650 27px/1.12 "Avenir Next", "Segoe UI", system-ui, sans-serif;
      letter-spacing: -0.025em;
    }
    .ors-setup__copy { margin: 0 0 24px; color: var(--ors-muted); font-size: 14px; line-height: 1.55; }
    .ors-setup__copy a, .ors-setup__text-button { color: var(--ors-accent); }
    .ors-setup__label { display: block; margin: 0 0 9px; color: var(--ors-ink); font-size: 13px; font-weight: 650; }
    .ors-setup__input-wrap { position: relative; }
    .ors-setup__input {
      box-sizing: border-box;
      width: 100%;
      height: 52px;
      padding: 0 74px 0 15px;
      border: 1px solid var(--ors-line);
      border-radius: 13px;
      outline: none;
      color: var(--ors-ink);
      background: #0b1118;
      font: 13px/1 ui-monospace, "SFMono-Regular", Consolas, monospace;
    }
    .ors-setup__input:hover { border-color: rgba(255, 255, 255, 0.25); }
    .ors-setup__reveal {
      position: absolute;
      top: 4px;
      right: 4px;
      min-width: 62px;
      height: 44px;
      border: 0;
      border-radius: 10px;
      color: var(--ors-muted);
      background: transparent;
      cursor: pointer;
    }
    .ors-setup__hint { margin: 9px 0 0; color: var(--ors-muted); font-size: 12px; line-height: 1.45; }
    .ors-setup__actions { display: flex; align-items: center; gap: 10px; margin-top: 25px; }
    .ors-setup__primary, .ors-setup__secondary {
      min-height: 46px;
      padding: 0 18px;
      border-radius: 12px;
      font: 700 13px/1 "Avenir Next", "Segoe UI", system-ui, sans-serif;
      cursor: pointer;
    }
    .ors-setup__primary { flex: 1; border: 1px solid var(--ors-accent); color: var(--ors-accent-ink); background: var(--ors-accent); }
    .ors-setup__primary:hover { filter: brightness(1.07); transform: translateY(-1px); }
    .ors-setup__primary:disabled { cursor: wait; filter: grayscale(0.6); opacity: 0.62; transform: none; }
    .ors-setup__secondary { border: 1px solid var(--ors-line); color: var(--ors-ink); background: transparent; }
    .ors-setup__secondary:hover { border-color: rgba(255, 255, 255, 0.28); background: rgba(255, 255, 255, 0.04); }
    .ors-setup__text-button { min-height: 44px; border: 0; background: transparent; font-size: 12px; cursor: pointer; }
    .ors-setup__status { min-height: 22px; margin: 15px 0 0; color: var(--ors-muted); font-size: 12px; line-height: 1.45; }
    .ors-setup__status[data-kind="error"] { color: var(--ors-danger); }
    .ors-setup__status[data-kind="success"] { color: var(--ors-good); }
    .ors-setup__trust {
      display: grid;
      grid-template-columns: auto 1fr;
      gap: 10px;
      margin-top: 22px;
      padding: 13px 14px;
      border: 1px solid var(--ors-line);
      border-radius: 13px;
      color: var(--ors-muted);
      background: rgba(255, 255, 255, 0.025);
      font-size: 12px;
      line-height: 1.45;
    }
    .ors-setup__trust-mark { color: var(--ors-good); font-weight: 900; }
    .ors-setup__connected {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      width: fit-content;
      margin-bottom: 18px;
      padding: 7px 10px;
      border: 1px solid rgba(83, 211, 154, 0.38);
      border-radius: 999px;
      color: var(--ors-good);
      background: rgba(83, 211, 154, 0.08);
      font: 700 11px/1 ui-monospace, monospace;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }
    .ors-setup__connected::before { content: "✓"; }
    .ors-setup :focus-visible { outline: 3px solid var(--ors-focus); outline-offset: 3px; }
    #${SETUP_LAUNCHER_ID} {
      position: fixed;
      right: 22px;
      bottom: 22px;
      z-index: 9998;
      display: grid;
      grid-template-columns: auto 1fr;
      gap: 3px 11px;
      min-height: 54px;
      padding: 9px 17px 9px 12px;
      border: 1px solid rgba(244, 185, 66, 0.5);
      border-radius: 16px;
      color: #f5f4ef;
      background: #111821;
      box-shadow: 0 12px 36px rgba(0, 0, 0, 0.38);
      text-align: left;
      cursor: pointer;
    }
    #${SETUP_LAUNCHER_ID}::before {
      content: "1";
      grid-row: 1 / 3;
      display: grid;
      width: 34px;
      height: 34px;
      place-items: center;
      align-self: center;
      border-radius: 11px;
      color: #241704;
      background: #f4b942;
      font: 800 13px/1 ui-monospace, monospace;
    }
    #${SETUP_LAUNCHER_ID} span { color: #f4b942; font: 700 10px/1.1 ui-monospace, monospace; letter-spacing: .09em; text-transform: uppercase; }
    #${SETUP_LAUNCHER_ID} strong { font: 650 13px/1.2 "Avenir Next", "Segoe UI", system-ui, sans-serif; }
    #${SETUP_LAUNCHER_ID}:focus-visible { outline: 3px solid #8ed7ff; outline-offset: 3px; }
    @media (max-width: 680px) {
      .ors-setup { align-items: start; padding: 10px; overflow: auto; }
      .ors-setup__card { grid-template-columns: 1fr; max-height: none; border-radius: 19px; }
      .ors-setup__story { padding: 30px 25px; border-right: 0; border-bottom: 1px solid var(--ors-line); }
      .ors-setup h2 { max-width: 14ch; font-size: 34px; }
      .ors-setup__lede { margin-bottom: 21px; }
      .ors-setup__steps { grid-template-columns: repeat(3, 1fr); gap: 8px; }
      .ors-setup__steps li { min-height: 0; padding: 37px 4px 0 0; font-size: 11px; }
      .ors-setup__steps li::before { top: 0; }
      .ors-setup__main { min-height: 0; padding: 35px 24px 30px; }
      .ors-setup__actions { align-items: stretch; flex-direction: column; }
      .ors-setup__primary, .ors-setup__secondary { width: 100%; }
    }
    @media (prefers-reduced-motion: no-preference) {
      .ors-setup { animation: ors-fade 150ms ease-out; }
      .ors-setup__card { animation: ors-rise 220ms cubic-bezier(.2,.8,.2,1); }
      .ors-setup__primary { transition: filter 120ms ease, transform 120ms ease; }
      #${SETUP_LAUNCHER_ID} { animation: ors-rise 220ms cubic-bezier(.2,.8,.2,1); }
    }
    @keyframes ors-fade { from { opacity: 0; } }
    @keyframes ors-rise { from { opacity: 0; transform: translateY(12px) scale(.985); } }
    @media (forced-colors: active) {
      .ors-setup, .ors-setup__card, .ors-setup__story, .ors-setup__input, #${SETUP_LAUNCHER_ID} { forced-color-adjust: auto; }
      .ors-setup__primary, .ors-setup__secondary, .ors-setup__input { border: 2px solid ButtonText; }
    }
  `;
  document.head.append(style);
}

function focusableElements(root) {
  return [
    ...root.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  ].filter((element) => !element.hidden && element.offsetParent !== null);
}

function closeSetupWizard({ rememberDismissal = true } = {}) {
  if (studioState.setupSaving) return;
  const overlay = document.getElementById(SETUP_DIALOG_ID);
  if (!overlay) return;
  const keyInput = overlay.querySelector(
    'input[type="password"], input[data-api-key]',
  );
  if (keyInput) keyInput.value = "";
  const returnFocus = overlay.__returnFocus;
  overlay.remove();
  if (rememberDismissal && !studioState.status?.credentials?.configured) {
    try {
      window.sessionStorage.setItem("openrouter-studio-setup-dismissed", "1");
    } catch {
      // Some privacy modes disable session storage; dismissal still works for this view.
    }
  }
  returnFocus?.focus?.();
}

function setupStatusMessage(statusElement, message, kind = "status") {
  statusElement.dataset.kind = kind;
  statusElement.setAttribute("role", kind === "error" ? "alert" : "status");
  statusElement.textContent = message;
}

function setCredentialMutationActive(stage, active) {
  studioState.setupSaving = active;
  const overlay = stage.closest(`#${SETUP_DIALOG_ID}`);
  const closeButton = overlay?.querySelector("[data-close-dialog]");
  if (closeButton) closeButton.disabled = active;
  if (overlay) overlay.dataset.mutating = String(active);
}

function focusCredentialStage(stage) {
  window.requestAnimationFrame(() => {
    const target =
      stage.querySelector("[data-api-key]:not([disabled])") ??
      stage.querySelector("#ors-setup-stage-title") ??
      stage
        .closest(`#${SETUP_DIALOG_ID}`)
        ?.querySelector("[data-close-dialog]");
    target?.focus();
  });
}

function renderCredentialStage(stage, { replace = false } = {}) {
  const credentials = studioState.status?.credentials ?? {};
  const configured = Boolean(credentials.configured);
  const environmentManaged = configured && credentials.source === "environment";
  const browserCanSave = isLoopbackBrowser();

  if (environmentManaged) {
    stage.innerHTML = `
      <div class="ors-setup__connected">Connected</div>
      <p class="ors-setup__kicker">Managed by ComfyUI</p>
      <h3 id="ors-setup-stage-title" tabindex="-1">Your key is already active</h3>
      <p class="ors-setup__copy">ComfyUI received this key from the <code>OPENROUTER_API_KEY</code> environment variable. For safety, a browser cannot replace or remove it.</p>
      <div class="ors-setup__trust"><span class="ors-setup__trust-mark">✓</span><span>OpenRouter Studio is ready. Your key stays outside workflows and is never shown on this page.</span></div>
      <div class="ors-setup__actions"><button class="ors-setup__primary" type="button" data-close-setup>Start creating</button></div>
    `;
    stage
      .querySelector("[data-close-setup]")
      ?.addEventListener("click", () =>
        closeSetupWizard({ rememberDismissal: false }),
      );
    return;
  }

  if (configured && !browserCanSave) {
    stage.innerHTML = `
      <div class="ors-setup__connected">Connected</div>
      <p class="ors-setup__kicker">Remote view</p>
      <h3 id="ors-setup-stage-title" tabindex="-1">Your key remains active</h3>
      <p class="ors-setup__copy">For safety, browser credential changes are available only on the local ComfyUI page. To replace or disconnect this key, run <code>scripts/quick_setup.py</code> on the computer hosting ComfyUI.</p>
      <div class="ors-setup__trust"><span class="ors-setup__trust-mark">✓</span><span>Remote image and video workflows can still use the configured key. It is never exposed in this page.</span></div>
      <div class="ors-setup__actions"><button class="ors-setup__primary" type="button" data-close-setup>Close</button></div>
    `;
    stage
      .querySelector("[data-close-setup]")
      ?.addEventListener("click", () =>
        closeSetupWizard({ rememberDismissal: false }),
      );
    return;
  }

  if (configured && !replace) {
    stage.innerHTML = `
      <div class="ors-setup__connected">Ready</div>
      <p class="ors-setup__kicker">Setup complete</p>
      <h3 id="ors-setup-stage-title" tabindex="-1">OpenRouter is connected</h3>
      <p class="ors-setup__copy">Your credential is stored outside workflows in ComfyUI's private local data. You can now use every OpenRouter Studio image and video node.</p>
      <div class="ors-setup__trust"><span class="ors-setup__trust-mark">✓</span><span>No key is written to node widgets, workflow JSON, prompts, or the job ledger.</span></div>
      <div class="ors-setup__actions">
        <button class="ors-setup__primary" type="button" data-close-setup>Start creating</button>
        <button class="ors-setup__secondary" type="button" data-replace-key>Replace key</button>
      </div>
      <button class="ors-setup__text-button" type="button" data-disconnect-key>Disconnect this computer</button>
      <p class="ors-setup__status" aria-live="polite" data-setup-status></p>
    `;
    stage
      .querySelector("[data-close-setup]")
      ?.addEventListener("click", () =>
        closeSetupWizard({ rememberDismissal: false }),
      );
    stage.querySelector("[data-replace-key]")?.addEventListener("click", () => {
      renderCredentialStage(stage, { replace: true });
      focusCredentialStage(stage);
    });
    stage
      .querySelector("[data-disconnect-key]")
      ?.addEventListener("click", async () => {
        const statusElement = stage.querySelector("[data-setup-status]");
        if (
          !window.confirm(
            "Disconnect OpenRouter Studio on this computer? This does not delete your OpenRouter account or remote API key.",
          )
        )
          return;
        if (studioState.setupSaving) return;
        setCredentialMutationActive(stage, true);
        for (const control of stage.querySelectorAll("button")) {
          control.disabled = true;
        }
        setupStatusMessage(statusElement, "Disconnecting local access…");
        try {
          const response = await api.fetchApi(`${API_ROOT}/credentials`, {
            method: "DELETE",
            headers: { "Content-Type": "application/json", ...SETUP_HEADER },
            body: JSON.stringify({ confirm: true }),
            cache: "no-store",
          });
          await readJson(response);
          studioState.status = null;
          await fetchStudioStatus({ force: true });
          setCredentialMutationActive(stage, false);
          renderCredentialStage(stage);
          focusCredentialStage(stage);
        } catch (error) {
          setCredentialMutationActive(stage, false);
          for (const control of stage.querySelectorAll("button")) {
            control.disabled = false;
          }
          setupStatusMessage(
            statusElement,
            error?.message ||
              "Could not disconnect the key. Run scripts/quick_setup.py from a terminal.",
            "error",
          );
        }
      });
    return;
  }

  stage.innerHTML = `
    <p class="ors-setup__kicker">${replace ? "Replace connection" : "One-time setup"}</p>
    <h3 id="ors-setup-stage-title" tabindex="-1">${replace ? "Paste the new API key" : "Paste your API key"}</h3>
    <p class="ors-setup__copy">
      ${browserCanSave ? `No key yet? <a href="${OPENROUTER_KEYS_URL}" target="_blank" rel="noopener noreferrer">Create one at OpenRouter</a>, copy it, then return here.` : "For security, browser setup works only when ComfyUI is opened on localhost."}
    </p>
    <form data-credential-form novalidate aria-describedby="ors-key-hint">
      <label class="ors-setup__label" for="ors-api-key">OpenRouter API key</label>
      <div class="ors-setup__input-wrap">
        <input class="ors-setup__input" id="ors-api-key" data-api-key type="password" name="openrouter-api-key" autocomplete="new-password" autocapitalize="none" autocorrect="off" spellcheck="false" inputmode="text" placeholder="sk-or-v1-…" ${browserCanSave ? "" : "disabled"}>
        <button class="ors-setup__reveal" type="button" data-reveal-key aria-label="Show API key" aria-controls="ors-api-key" aria-pressed="false" ${browserCanSave ? "" : "disabled"}>Show</button>
      </div>
      <p class="ors-setup__hint" id="ors-key-hint">Your key is stored in ComfyUI's owner-private local data, outside every workflow.</p>
      <div class="ors-setup__actions">
        <button class="ors-setup__primary" type="submit" ${browserCanSave ? "" : "disabled"}>${replace ? "Replace saved key" : "Connect OpenRouter"}</button>
        <button class="ors-setup__secondary" type="button" data-cancel-setup>${replace ? "Back" : "Not now"}</button>
      </div>
      <p class="ors-setup__status" aria-live="polite" data-setup-status>${browserCanSave ? "" : "Run scripts/quick_setup.py inside the node folder, then restart ComfyUI."}</p>
      <div class="ors-setup__trust"><span class="ors-setup__trust-mark">✓</span><span>Stored only in ComfyUI's owner-private local data. Never placed in a workflow. Browser setup is blocked over LAN or remote access.</span></div>
    </form>
  `;

  const form = stage.querySelector("[data-credential-form]");
  const input = stage.querySelector("[data-api-key]");
  const reveal = stage.querySelector("[data-reveal-key]");
  const statusElement = stage.querySelector("[data-setup-status]");
  const submit = form?.querySelector('button[type="submit"]');

  reveal?.addEventListener("click", () => {
    const showing = input.type === "text";
    input.type = showing ? "password" : "text";
    reveal.setAttribute("aria-pressed", String(!showing));
    reveal.textContent = showing ? "Show" : "Hide";
    reveal.setAttribute(
      "aria-label",
      showing ? "Show API key" : "Hide API key",
    );
    input.focus();
  });
  stage.querySelector("[data-cancel-setup]")?.addEventListener("click", () => {
    input.value = "";
    if (replace) {
      renderCredentialStage(stage);
      focusCredentialStage(stage);
    } else closeSetupWizard();
  });

  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (studioState.setupSaving) return;
    let apiKey = input.value.trim();
    if (!/^sk-or-v1-[A-Za-z0-9_-]{16,256}$/.test(apiKey)) {
      input.value = "";
      apiKey = "";
      setupStatusMessage(
        statusElement,
        "That does not look like a current OpenRouter key. Copy the entire key beginning with sk-or-v1- and try again.",
        "error",
      );
      input.focus();
      return;
    }

    setCredentialMutationActive(stage, true);
    form.setAttribute("aria-busy", "true");
    submit.disabled = true;
    input.disabled = true;
    reveal.disabled = true;
    setupStatusMessage(statusElement, "Saving securely on this computer…");
    input.value = "";
    let serializedCredential = "";
    try {
      serializedCredential = JSON.stringify(
        replace ? { api_key: apiKey, replace: true } : { api_key: apiKey },
      );
      apiKey = "";
      const response = await api.fetchApi(`${API_ROOT}/credentials`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...SETUP_HEADER },
        body: serializedCredential,
        cache: "no-store",
      });
      serializedCredential = "";
      const saved = await readJson(response);
      studioState.status = {
        ...(studioState.status ?? {}),
        ok: true,
        credentials: saved.credentials ?? {
          configured: true,
          source: "secure local file",
        },
      };
      redrawStudioNodes();
      syncSetupLauncher();
      setCredentialMutationActive(stage, false);
      renderCredentialStage(stage);
      const successStatus = stage.querySelector("[data-setup-status]");
      if (successStatus) {
        setupStatusMessage(
          successStatus,
          "Connected securely. You can start creating now.",
          "success",
        );
      }
      focusCredentialStage(stage);
      void fetchStudioStatus({ force: true });
    } catch (error) {
      apiKey = "";
      input.disabled = false;
      reveal.disabled = false;
      submit.disabled = false;
      form.removeAttribute("aria-busy");
      const fallback =
        error?.status === 403
          ? "Browser setup is available only from the local ComfyUI page. Run scripts/quick_setup.py instead."
          : error?.status === 409
            ? "A credential is already managed here. Close this window and reopen setup to review it."
            : "The key could not be saved. Check that it was copied completely, then try again.";
      setupStatusMessage(statusElement, error?.message || fallback, "error");
      input.focus();
    } finally {
      apiKey = "";
      serializedCredential = "";
      setCredentialMutationActive(stage, false);
    }
  });
}

function openSetupWizard({
  replace = false,
  trigger = document.activeElement,
} = {}) {
  injectSetupStyles();
  const existing = document.getElementById(SETUP_DIALOG_ID);
  if (existing) {
    const stage = existing.querySelector("[data-credential-stage]");
    focusCredentialStage(stage);
    return;
  }

  const overlay = document.createElement("div");
  overlay.id = SETUP_DIALOG_ID;
  overlay.className = "ors-setup";
  overlay.setAttribute("role", "presentation");
  overlay.__returnFocus = trigger;
  overlay.innerHTML = `
    <section class="ors-setup__card" role="dialog" aria-modal="true" aria-labelledby="ors-setup-title" aria-describedby="ors-setup-description">
      <button class="ors-setup__close" type="button" aria-label="Close OpenRouter setup" data-close-dialog>×</button>
      <div class="ors-setup__story">
        <p class="ors-setup__eyebrow">OpenRouter Studio</p>
        <h2 id="ors-setup-title">One key. The whole studio.</h2>
        <p class="ors-setup__lede" id="ors-setup-description">Connect once, then generate images and videos through every supported OpenRouter model.</p>
        <ol class="ors-setup__steps">
          <li><strong>Get a key</strong>OpenRouter gives you one private key.</li>
          <li><strong>Paste it here</strong>It stays outside every workflow.</li>
          <li><strong>Start creating</strong>Choose a model and queue your workflow.</li>
        </ol>
      </div>
      <div class="ors-setup__main" data-credential-stage></div>
    </section>
  `;
  document.body.append(overlay);
  const stage = overlay.querySelector("[data-credential-stage]");
  renderCredentialStage(stage, { replace });

  overlay
    .querySelector("[data-close-dialog]")
    ?.addEventListener("click", () => closeSetupWizard());
  overlay.addEventListener("mousedown", (event) => {
    if (event.target === overlay) closeSetupWizard();
  });
  overlay.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      closeSetupWizard();
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = focusableElements(overlay);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable.at(-1);
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });
  requestAnimationFrame(() => {
    focusCredentialStage(stage);
  });
}

function syncSetupLauncher() {
  const configured = Boolean(studioState.status?.credentials?.configured);
  const existing = document.getElementById(SETUP_LAUNCHER_ID);
  if (configured || studioState.status?.ok === false) {
    existing?.remove();
    return;
  }
  if (existing) return;
  injectSetupStyles();
  const launcher = document.createElement("button");
  launcher.id = SETUP_LAUNCHER_ID;
  launcher.type = "button";
  launcher.setAttribute(
    "aria-label",
    "Add an OpenRouter API key to finish setup",
  );
  launcher.innerHTML =
    "<span>OpenRouter Studio</span><strong>Add your API key</strong>";
  launcher.addEventListener("click", () =>
    openSetupWizard({ trigger: launcher }),
  );
  document.body.append(launcher);
}

function maybeShowFirstRunSetup() {
  if (studioState.setupAutoShown || studioState.status?.credentials?.configured)
    return;
  let dismissed = false;
  try {
    dismissed =
      window.sessionStorage.getItem("openrouter-studio-setup-dismissed") ===
      "1";
  } catch {
    dismissed = false;
  }
  if (dismissed) return;
  studioState.setupAutoShown = true;
  window.setTimeout(() => openSetupWizard({ trigger: null }), 450);
}

async function refreshCatalogue() {
  if (studioState.refreshing) return;
  studioState.refreshing = true;
  try {
    const response = await api.fetchApi(`${API_ROOT}/catalog/refresh`, {
      method: "POST",
      cache: "no-store",
    });
    const body = await readJson(response);
    studioState.status = null;
    await fetchStudioStatus({ force: true });
    const counts = body.catalog?.counts ?? {};
    showDialog(
      "OpenRouter catalogue refreshed",
      `${counts.images ?? 0} image models and ${counts.videos ?? 0} video models are available.`,
    );
  } catch (error) {
    showDialog(
      "OpenRouter catalogue refresh failed",
      error?.message ?? String(error),
    );
  } finally {
    studioState.refreshing = false;
  }
}

app.registerExtension({
  name: EXTENSION_NAME,

  beforeRegisterNodeDef(nodeType, nodeData) {
    const nodeId = nodeData?.name ?? nodeType?.comfyClass;
    if (!LEGACY_GENERATION_NODE_IDS.has(nodeId)) return;
    if (nodeType.prototype.__openRouterStudioMigratesVersion010) return;
    nodeType.prototype.__openRouterStudioMigratesVersion010 = true;

    const previousConfigure = nodeType.prototype.configure;
    nodeType.prototype.configure = function configureOpenRouterStudio(
      serialized,
    ) {
      migrateLegacyGenerationWidgets(this, serialized);
      return previousConfigure.apply(this, arguments);
    };
  },

  async setup() {
    injectSetupStyles();
    await fetchStudioStatus();
    syncSetupLauncher();
    maybeShowFirstRunSetup();
  },

  nodeCreated(node) {
    if (!isStudioNode(node)) return;
    attachStatusBadge(node);
    fetchStudioStatus();
  },

  getNodeMenuItems(node) {
    if (!isStudioNode(node)) return [];
    const presentation = statusPresentation();
    return [
      null,
      {
        content: `OpenRouter Studio: ${presentation.label.replace("OR · ", "")}`,
        disabled: true,
      },
      {
        content: "Refresh OpenRouter catalogue",
        callback: refreshCatalogue,
      },
      {
        content: studioState.status?.credentials?.configured
          ? "OpenRouter connection settings"
          : "Set up OpenRouter API key",
        callback: () => openSetupWizard(),
      },
    ];
  },
});
