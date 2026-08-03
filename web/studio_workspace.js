import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import {
  collectPromptClosure,
  itemsInSelectionOrder,
  normalizeWidgetAssignment,
  referenceDispatchPresentation,
  referencePromptAnalysis,
  referenceRoleInstruction,
  referenceRoleOptions,
  referenceToken,
  reorderSelection,
  videoReferencePlan,
} from "./studio_logic.js";

const EXTENSION_NAME = "OpenRouterStudio.Workspace";
const API_ROOT = "/openrouter_studio";
const WORKSPACE_ID = "orsw-workspace";
const LAUNCHER_ID = "orsw-launcher";
const STYLE_ID = "orsw-styles";
const ASSET_DRAG_TYPE = "application/x-openrouter-studio-asset";
const FAVORITES_KEY = "openrouter-studio-model-favorites-v1";
const RECENTS_KEY = "openrouter-studio-model-recents-v1";

const BUILTIN_TECHNIQUES = [
  {
    id: "product-portrait",
    media: "image",
    number: "01",
    name: "Product portrait",
    description: "A clean campaign frame with room for brand typography.",
    prompt:
      "Create a premium editorial product portrait of the referenced object. Preserve its exact proportions, materials, markings, and logo. Controlled studio light, tactile shadows, restrained set design, no added text.",
    aspect_ratio: "4:5",
    resolution: "2K",
    tags: ["product", "reference"],
  },
  {
    id: "character-sheet",
    media: "image",
    number: "02",
    name: "Character sheet",
    description:
      "Lock a character across front, profile, and expression studies.",
    prompt:
      "Create a production-ready character reference sheet for the referenced character: full-body front, three-quarter, side profile, and six clear facial expressions. Keep identity, proportions, costume, palette, and line language perfectly consistent. Neutral studio background, no captions.",
    aspect_ratio: "16:9",
    resolution: "2K",
    tags: ["character", "reference"],
  },
  {
    id: "animate-still",
    media: "video",
    number: "03",
    name: "Animate a still",
    description:
      "Turn the first selected image into a restrained cinematic shot.",
    prompt:
      "Animate the referenced first frame with natural secondary motion and physically plausible depth. Preserve subject identity, wardrobe, composition, lighting, and environment. One deliberate camera move; no cuts, morphing, duplicated limbs, or added text.",
    aspect_ratio: "16:9",
    duration: 5,
    reference_mode: "first-frame",
    tags: ["motion", "reference"],
  },
  {
    id: "first-last",
    media: "video",
    number: "04",
    name: "First → last frame",
    description: "Design a controlled transition between two selected frames.",
    prompt:
      "Create one continuous, believable shot that begins exactly at the first reference frame and resolves exactly into the last. Preserve identity and scene geometry. Make the transition motivated, temporally smooth, and free of cuts or dissolves.",
    aspect_ratio: "16:9",
    duration: 5,
    reference_mode: "first-last",
    tags: ["transition", "reference"],
  },
  {
    id: "vertical-social",
    media: "video",
    number: "05",
    name: "Vertical social shot",
    description: "A composed 9:16 motion beat with safe space for captions.",
    prompt:
      "Create a concise vertical social video with an immediate visual hook, one readable action, clean subject separation, and controlled camera motion. Keep the central action inside the middle safe area and leave breathing room for captions. No generated text.",
    aspect_ratio: "9:16",
    duration: 5,
    tags: ["social", "fast"],
  },
  {
    id: "storyboard-frame",
    media: "image",
    number: "06",
    name: "Storyboard frame",
    description: "A cinematic keyframe ready to branch into motion.",
    prompt:
      "Create a decisive cinematic storyboard keyframe. Prioritize readable staging, silhouette, eyelines, depth, and a single story beat. Production design should be specific and coherent. No panels, borders, labels, or generated text.",
    aspect_ratio: "16:9",
    resolution: "1K",
    tags: ["story", "cinematic"],
  },
];

const state = {
  open: false,
  returnFocus: null,
  tab: "create",
  media: "image",
  catalogue: { image: [], video: [] },
  jobs: [],
  assets: [],
  techniques: BUILTIN_TECHNIQUES,
  selectedModel: { image: "auto", video: "auto" },
  prompt: { image: "", video: "" },
  format: {
    image: { aspect_ratio: "1:1", resolution: "1K", output_format: "png" },
    video: { aspect_ratio: "16:9", resolution: "720p", duration: 5 },
  },
  selectedAssets: new Set(),
  referenceRoles: Object.create(null),
  referenceRoleInstructions: Object.create(null),
  referenceInspector: null,
  activeTechnique: null,
  techniqueInputs: {},
  techniqueSettings: {},
  favorites: new Set(readStoredArray(FAVORITES_KEY)),
  recents: readStoredArray(RECENTS_KEY),
  explorer: {
    query: "",
    speed: "any",
    price: "any",
    resolution: "any",
    duration: "any",
    references: false,
    audio: false,
    sort: "recommended",
  },
  rail: "jobs",
  library: "jobs",
  loading: false,
  loadErrors: [],
  actionMessage: "",
  actionKind: "status",
  creating: false,
  jobsTimer: null,
  editor: null,
};

function readStoredArray(key) {
  try {
    const value = JSON.parse(window.localStorage.getItem(key) || "[]");
    return Array.isArray(value) ? value.map(String) : [];
  } catch {
    return [];
  }
}

function storeArray(key, value) {
  try {
    window.localStorage.setItem(key, JSON.stringify([...value]));
  } catch {
    // Private browsing may disable local storage; the in-memory choice still works.
  }
}

function dom(tag, options = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(options)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "className") element.className = value;
    else if (key === "text") element.textContent = String(value);
    else if (key === "dataset") {
      for (const [dataKey, dataValue] of Object.entries(value)) {
        element.dataset[dataKey] = String(dataValue);
      }
    } else if (key === "style") Object.assign(element.style, value);
    else if (key.startsWith("on") && typeof value === "function") {
      element.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (/^aria[A-Z]/.test(key)) {
      const attribute = `aria-${key
        .slice(4)
        .replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`)
        .replace(/^-/, "")}`;
      element.setAttribute(attribute, String(value));
    } else if (key in element && !key.startsWith("aria")) {
      try {
        element[key] = value;
      } catch {
        element.setAttribute(key, String(value));
      }
    } else element.setAttribute(key, value === true ? "" : String(value));
  }
  const append = (child) => {
    if (child === undefined || child === null || child === false) return;
    if (Array.isArray(child)) child.forEach(append);
    else
      element.append(
        child instanceof Node ? child : document.createTextNode(String(child)),
      );
  };
  children.forEach(append);
  return element;
}

function button(label, className, onClick, options = {}) {
  return dom(
    "button",
    { type: "button", className, onClick, ...options },
    label,
  );
}

function iconText(symbol, label) {
  return dom(
    "span",
    { className: "orsw-icon-label" },
    dom("span", { className: "orsw-icon", text: symbol, ariaHidden: "true" }),
    dom("span", { text: label }),
  );
}

function injectStyles() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
    #${WORKSPACE_ID}, .orsw-editor {
      --orsw-paper: #f2efe7;
      --orsw-ink: #f4f1e8;
      --orsw-muted: #9da8ad;
      --orsw-dim: #68747a;
      --orsw-black: #080a0b;
      --orsw-desk: #0d1113;
      --orsw-panel: #12181b;
      --orsw-panel-2: #171f22;
      --orsw-line: rgba(226, 235, 235, .13);
      --orsw-line-strong: rgba(226, 235, 235, .24);
      --orsw-saffron: #f2b743;
      --orsw-saffron-ink: #251800;
      --orsw-cyan: #6dd8e8;
      --orsw-good: #71d7aa;
      --orsw-danger: #ff8d80;
      --orsw-focus: #9ce9f6;
      --orsw-serif: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
      --orsw-sans: "Avenir Next", Avenir, "Segoe UI", system-ui, sans-serif;
      --orsw-mono: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
      color: var(--orsw-ink);
      font-family: var(--orsw-sans);
    }
    #${WORKSPACE_ID} {
      position: fixed;
      inset: 0;
      z-index: 100020;
      display: grid;
      place-items: center;
      padding: clamp(8px, 1.8vw, 26px);
      background:
        radial-gradient(circle at 14% 8%, rgba(109, 216, 232, .13), transparent 31%),
        radial-gradient(circle at 89% 84%, rgba(242, 183, 67, .12), transparent 33%),
        rgba(3, 5, 6, .82);
      backdrop-filter: blur(15px) saturate(.78);
    }
    .orsw-shell {
      position: relative;
      display: grid;
      grid-template-rows: auto minmax(0, 1fr);
      width: min(1500px, 100%);
      height: min(940px, calc(100vh - clamp(16px, 3.6vw, 52px)));
      overflow: hidden;
      border: 1px solid var(--orsw-line-strong);
      border-radius: 23px;
      background:
        linear-gradient(rgba(255,255,255,.018) 1px, transparent 1px),
        linear-gradient(90deg, rgba(255,255,255,.018) 1px, transparent 1px),
        var(--orsw-desk);
      background-size: 42px 42px;
      box-shadow: 0 40px 120px rgba(0,0,0,.64);
    }
    .orsw-header {
      display: grid;
      grid-template-columns: minmax(220px, .72fr) auto minmax(220px, .72fr);
      align-items: center;
      min-height: 72px;
      border-bottom: 1px solid var(--orsw-line);
      background: rgba(8, 11, 12, .9);
    }
    .orsw-brand { display: flex; align-items: center; gap: 13px; min-width: 0; padding: 0 22px; }
    .orsw-brand__mark {
      display: grid; width: 35px; height: 35px; place-items: center; flex: 0 0 auto;
      border: 1px solid rgba(242,183,67,.42); border-radius: 11px;
      color: var(--orsw-saffron); background: rgba(242,183,67,.07);
      font: 800 11px/1 var(--orsw-mono); letter-spacing: -.06em;
    }
    .orsw-brand strong { display: block; overflow: hidden; font: 650 14px/1.1 var(--orsw-sans); text-overflow: ellipsis; white-space: nowrap; }
    .orsw-brand small { display: block; margin-top: 4px; color: var(--orsw-muted); font: 600 9px/1 var(--orsw-mono); letter-spacing: .12em; text-transform: uppercase; }
    .orsw-nav { display: flex; align-self: stretch; }
    .orsw-nav button {
      position: relative; min-width: 92px; padding: 0 14px; border: 0; color: var(--orsw-muted);
      background: transparent; font: 650 11px/1 var(--orsw-sans); cursor: pointer;
    }
    .orsw-nav button:hover { color: var(--orsw-ink); background: rgba(255,255,255,.025); }
    .orsw-nav button[aria-selected="true"] { color: var(--orsw-ink); }
    .orsw-nav button[aria-selected="true"]::after {
      content: ""; position: absolute; right: 16px; bottom: -1px; left: 16px; height: 2px; background: var(--orsw-saffron);
    }
    .orsw-header__actions { display: flex; justify-content: flex-end; align-items: center; gap: 8px; padding: 0 17px; }
    .orsw-media-switch { display: inline-flex; padding: 3px; border: 1px solid var(--orsw-line); border-radius: 999px; background: rgba(255,255,255,.025); }
    .orsw-media-switch button { min-height: 31px; padding: 0 12px; border: 0; border-radius: 999px; color: var(--orsw-muted); background: transparent; font: 700 10px/1 var(--orsw-mono); cursor: pointer; text-transform: uppercase; }
    .orsw-media-switch button[aria-pressed="true"] { color: var(--orsw-black); background: var(--orsw-cyan); }
    .orsw-close { display: grid; width: 38px; height: 38px; place-items: center; border: 0; border-radius: 50%; color: var(--orsw-muted); background: transparent; font-size: 23px; cursor: pointer; }
    .orsw-close:hover { color: var(--orsw-ink); background: rgba(255,255,255,.07); }
    .orsw-body { display: grid; grid-template-columns: minmax(0, 1fr) 330px; min-height: 0; }
    .orsw-main { min-width: 0; overflow: auto; overscroll-behavior: contain; }
    .orsw-rail { min-width: 0; overflow: hidden; border-left: 1px solid var(--orsw-line); background: rgba(8,12,14,.72); }
    .orsw-kicker { margin: 0 0 10px; color: var(--orsw-saffron); font: 750 9px/1.2 var(--orsw-mono); letter-spacing: .17em; text-transform: uppercase; }
    .orsw-display { margin: 0; font: 540 clamp(31px, 4vw, 57px)/.96 var(--orsw-serif); letter-spacing: -.045em; }
    .orsw-deck { max-width: 62ch; margin: 16px 0 0; color: var(--orsw-muted); font-size: 13px; line-height: 1.6; }
    .orsw-create { display: grid; grid-template-columns: minmax(320px, .88fr) minmax(360px, 1.12fr); min-height: 100%; }
    .orsw-create__brief { position: relative; padding: clamp(28px, 4vw, 64px); border-right: 1px solid var(--orsw-line); background: linear-gradient(150deg, rgba(242,183,67,.055), transparent 38%); }
    .orsw-create__brief::after { content: "OPEN / ROUTE"; position: absolute; right: 22px; bottom: 19px; color: rgba(255,255,255,.055); font: 800 clamp(27px,4vw,58px)/1 var(--orsw-mono); letter-spacing: -.08em; writing-mode: vertical-rl; pointer-events: none; }
    .orsw-compose { padding: clamp(26px, 3vw, 48px); }
    .orsw-field { display: grid; gap: 9px; margin-bottom: 22px; }
    .orsw-field label, .orsw-label { color: var(--orsw-muted); font: 700 10px/1.2 var(--orsw-mono); letter-spacing: .09em; text-transform: uppercase; }
    .orsw-field-note { margin: -2px 0 0; color: var(--orsw-dim); font-size: 10px; line-height: 1.45; }
    .orsw-textarea, .orsw-input, .orsw-select {
      box-sizing: border-box; width: 100%; border: 1px solid var(--orsw-line); border-radius: 13px; outline: 0;
      color: var(--orsw-ink); background: rgba(3,7,8,.72); font: 500 13px/1.5 var(--orsw-sans);
    }
    .orsw-textarea { min-height: 146px; resize: vertical; padding: 15px 16px; }
    .orsw-input, .orsw-select { min-height: 43px; padding: 0 12px; }
    .orsw-textarea:hover, .orsw-input:hover, .orsw-select:hover { border-color: var(--orsw-line-strong); }
    .orsw-model-pick { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: 8px; }
    .orsw-model-button { display: grid; grid-template-columns: auto minmax(0,1fr) auto; align-items: center; gap: 11px; min-width: 0; min-height: 56px; padding: 8px 13px; border: 1px solid var(--orsw-line); border-radius: 13px; color: var(--orsw-ink); background: rgba(3,7,8,.72); text-align: left; cursor: pointer; }
    .orsw-model-button:hover { border-color: rgba(109,216,232,.46); }
    .orsw-model-button__glyph { display: grid; width: 30px; height: 30px; place-items: center; border-radius: 9px; color: var(--orsw-cyan); background: rgba(109,216,232,.09); font: 800 10px/1 var(--orsw-mono); }
    .orsw-model-button strong, .orsw-model-button small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .orsw-model-button strong { font-size: 12px; } .orsw-model-button small { margin-top: 4px; color: var(--orsw-muted); font-size: 10px; }
    .orsw-grid-fields { display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 10px; }
    .orsw-format { display: grid; gap: 7px; }
    .orsw-ref-head { display: flex; align-items: end; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
    .orsw-ref-head p { margin: 5px 0 0; color: var(--orsw-dim); font-size: 11px; }
    .orsw-ref-strip { display: flex; min-height: 82px; gap: 8px; padding: 9px; overflow-x: auto; border: 1px dashed var(--orsw-line-strong); border-radius: 14px; }
    .orsw-ref-empty { align-self: center; width: 100%; color: var(--orsw-dim); font-size: 11px; text-align: center; }
    .orsw-ref { position: relative; flex: 0 0 64px; height: 64px; overflow: hidden; border: 1px solid var(--orsw-line); border-radius: 10px; background: var(--orsw-panel-2); }
    .orsw-ref img { width: 100%; height: 100%; object-fit: cover; }
    .orsw-ref__index { position: absolute; top: 3px; left: 3px; z-index: 1; display: grid; min-width: 21px; height: 21px; padding: 0 5px; place-items: center; border-radius: 999px; color: var(--orsw-black); background: var(--orsw-cyan); font: 800 9px/1 var(--orsw-mono); }
    .orsw-ref button { position: absolute; top: 3px; right: 3px; display: grid; width: 28px; height: 28px; place-items: center; border: 0; border-radius: 50%; color: white; background: rgba(0,0,0,.72); cursor: pointer; }
    .orsw-ref-inspector { margin-top: 10px; overflow: hidden; border: 1px solid var(--orsw-line); border-radius: 15px; background: rgba(4,8,9,.5); }
    .orsw-ref-inspector > summary { display: grid; grid-template-columns: minmax(0,1fr) auto; align-items: center; gap: 10px; min-height: 50px; padding: 0 14px; color: var(--orsw-ink); cursor: pointer; list-style: none; }
    .orsw-ref-inspector > summary::-webkit-details-marker { display: none; }
    .orsw-ref-inspector > summary::after { content: "+"; color: var(--orsw-cyan); font: 700 18px/1 var(--orsw-mono); }
    .orsw-ref-inspector[open] > summary::after { content: "−"; }
    .orsw-ref-inspector__title { display: block; font: 650 11px/1.25 var(--orsw-sans); }
    .orsw-ref-inspector__summary { display: block; margin-top: 4px; color: var(--orsw-dim); font: 550 9px/1.25 var(--orsw-mono); }
    .orsw-ref-inspector__body { padding: 0 12px 13px; border-top: 1px solid var(--orsw-line); }
    .orsw-ref-explainer { margin: 0; padding: 11px 2px; color: var(--orsw-muted); font-size: 10px; line-height: 1.5; }
    .orsw-ref-list { display: grid; gap: 7px; margin: 0; padding: 0; list-style: none; }
    .orsw-ref-row { display: grid; grid-template-columns: 52px minmax(125px,.9fr) minmax(145px,1fr) auto; gap: 10px; align-items: center; min-width: 0; padding: 9px; border: 1px solid var(--orsw-line); border-radius: 11px; background: rgba(255,255,255,.018); }
    .orsw-ref-row[data-state="error"] { border-color: rgba(255,141,128,.55); }
    .orsw-ref-row__thumb { position: relative; width: 52px; height: 52px; margin: 0; overflow: hidden; border-radius: 9px; background: var(--orsw-panel-2); }
    .orsw-ref-row__thumb img { width: 100%; height: 100%; object-fit: cover; }
    .orsw-ref-row__number { position: absolute; top: 3px; left: 3px; display: grid; min-width: 20px; height: 20px; padding: 0 4px; place-items: center; border-radius: 999px; color: var(--orsw-black); background: var(--orsw-cyan); font: 800 8px/1 var(--orsw-mono); }
    .orsw-ref-row__identity { min-width: 0; }
    .orsw-ref-row__identity strong { display: block; overflow: hidden; font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
    .orsw-ref-token { min-height: 28px; margin-top: 5px; padding: 0 7px; border: 1px solid rgba(109,216,232,.28); border-radius: 7px; color: var(--orsw-cyan); background: rgba(109,216,232,.05); font: 650 8px/1 var(--orsw-mono); cursor: pointer; }
    .orsw-ref-row__role { display: grid; gap: 5px; }
    .orsw-ref-row__role label { color: var(--orsw-dim); font: 650 8px/1 var(--orsw-mono); text-transform: uppercase; }
    .orsw-ref-row__role .orsw-select { min-height: 34px; border-radius: 9px; font-size: 10px; }
    .orsw-ref-row__meta { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 5px; }
    .orsw-ref-state { display: inline-flex; align-items: center; gap: 4px; color: var(--orsw-muted); font: 600 8px/1.2 var(--orsw-mono); }
    .orsw-ref-state::before { content: "○"; color: var(--orsw-dim); }
    .orsw-ref-state[data-state="explicit"]::before, .orsw-ref-state[data-state="guided"]::before, .orsw-ref-state[data-state="ready"]::before { content: "✓"; color: var(--orsw-good); }
    .orsw-ref-state[data-state="error"] { color: var(--orsw-danger); } .orsw-ref-state[data-state="error"]::before { content: "!"; color: var(--orsw-danger); }
    .orsw-ref-row__actions { display: grid; grid-template-columns: repeat(2,32px); gap: 4px; }
    .orsw-ref-row__actions button { display: grid; width: 32px; min-height: 32px; place-items: center; padding: 0; border: 1px solid var(--orsw-line); border-radius: 8px; color: var(--orsw-muted); background: transparent; cursor: pointer; }
    .orsw-ref-row__actions button:hover { color: var(--orsw-ink); border-color: var(--orsw-line-strong); }
    .orsw-ref-row__actions button:disabled { opacity: .28; cursor: default; }
    .orsw-ref-alert { margin: 9px 0 0; padding: 9px 11px; border-left: 2px solid var(--orsw-danger); color: var(--orsw-danger); background: rgba(255,141,128,.05); font-size: 9px; line-height: 1.45; }
    .orsw-ref-caveat { margin: 9px 2px 0; color: var(--orsw-dim); font-size: 9px; line-height: 1.45; }
    .orsw-ref-modal { position: absolute; inset: 0; z-index: 12; display: grid; place-items: center; padding: 18px; background: rgba(2,4,5,.78); backdrop-filter: blur(10px); }
    .orsw-ref-dialog { display: grid; grid-template-rows: auto minmax(0,1fr) auto; width: min(1060px,100%); max-height: min(800px,calc(100% - 16px)); overflow: hidden; border: 1px solid var(--orsw-line-strong); border-radius: 19px; background: var(--orsw-desk); box-shadow: 0 30px 100px rgba(0,0,0,.65); }
    .orsw-ref-dialog__head { display: flex; align-items: center; justify-content: space-between; gap: 18px; padding: 18px 20px; border-bottom: 1px solid var(--orsw-line); }
    .orsw-ref-dialog__head h2 { margin: 0; font: 550 26px/1 var(--orsw-serif); }
    .orsw-ref-dialog__head p { margin: 6px 0 0; color: var(--orsw-muted); font: 550 9px/1.3 var(--orsw-mono); }
    .orsw-ref-dialog__body { min-height: 0; overflow: auto; padding: 20px; }
    .orsw-ref-evidence { display: grid; grid-template-columns: minmax(0,.8fr) minmax(0,1.2fr); gap: 12px; }
    .orsw-ref-pane { min-width: 0; overflow: hidden; border: 1px solid var(--orsw-line); border-radius: 14px; background: rgba(255,255,255,.018); }
    .orsw-ref-pane__label { display: flex; justify-content: space-between; align-items: center; min-height: 42px; padding: 0 12px; border-bottom: 1px solid var(--orsw-line); color: var(--orsw-muted); font: 700 8px/1 var(--orsw-mono); letter-spacing: .08em; text-transform: uppercase; }
    .orsw-ref-pane__stage { display: grid; min-height: 290px; place-items: center; overflow: hidden; background: repeating-conic-gradient(#182023 0 25%,#101517 0 50%) 50%/18px 18px; }
    .orsw-ref-pane__stage img, .orsw-ref-pane__stage video { display: block; width: 100%; max-height: 430px; object-fit: contain; }
    .orsw-ref-missing { max-width: 32ch; padding: 28px; color: var(--orsw-dim); font-size: 11px; line-height: 1.55; text-align: center; }
    .orsw-ref-tabs { display: flex; flex-wrap: wrap; gap: 6px; }
    .orsw-ref-tabs button { min-height: 31px; padding: 0 9px; border: 1px solid var(--orsw-line); border-radius: 8px; color: var(--orsw-muted); background: transparent; font: 650 8px/1 var(--orsw-mono); cursor: pointer; }
    .orsw-ref-tabs button[aria-pressed="true"] { color: var(--orsw-black); border-color: var(--orsw-cyan); background: var(--orsw-cyan); }
    .orsw-ref-journey { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 8px; margin-top: 12px; }
    .orsw-ref-step { padding: 12px; border: 1px solid var(--orsw-line); border-radius: 11px; }
    .orsw-ref-step strong { display: block; font-size: 10px; } .orsw-ref-step small { display: block; margin-top: 5px; color: var(--orsw-dim); font-size: 9px; line-height: 1.4; }
    .orsw-ref-step[data-state="done"] { border-color: rgba(113,215,170,.38); } .orsw-ref-step[data-state="active"] { border-color: rgba(109,216,232,.45); } .orsw-ref-step[data-state="unknown"], .orsw-ref-step[data-state="warning"] { border-color: rgba(242,183,67,.52); } .orsw-ref-step[data-state="error"] { border-color: rgba(255,141,128,.55); }
    .orsw-ref-dialog__foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 14px 20px; border-top: 1px solid var(--orsw-line); }
    .orsw-ref-dialog__foot p { margin: 0; color: var(--orsw-dim); font-size: 9px; line-height: 1.4; }
    .orsw-ref-dialog__actions { display: flex; gap: 8px; }
    .orsw-actions { display: grid; grid-template-columns: minmax(0,1fr) auto; gap: 10px; margin-top: 25px; }
    .orsw-primary, .orsw-secondary, .orsw-quiet, .orsw-small {
      min-height: 44px; border-radius: 11px; font: 700 11px/1 var(--orsw-sans); cursor: pointer;
    }
    .orsw-primary { border: 1px solid var(--orsw-saffron); color: var(--orsw-saffron-ink); background: var(--orsw-saffron); }
    .orsw-primary:hover { filter: brightness(1.06); transform: translateY(-1px); }
    .orsw-primary:disabled { opacity: .52; cursor: wait; transform: none; }
    .orsw-secondary { padding: 0 15px; border: 1px solid var(--orsw-line-strong); color: var(--orsw-ink); background: transparent; }
    .orsw-secondary:hover, .orsw-small:hover { border-color: rgba(109,216,232,.5); background: rgba(109,216,232,.05); }
    .orsw-quiet { min-height: 38px; padding: 0 10px; border: 0; color: var(--orsw-cyan); background: transparent; }
    .orsw-small { min-height: 31px; padding: 0 9px; border: 1px solid var(--orsw-line); border-radius: 8px; color: var(--orsw-muted); background: transparent; font-size: 10px; }
    .orsw-small[aria-pressed="true"] { color: var(--orsw-black); border-color: var(--orsw-cyan); background: var(--orsw-cyan); }
    .orsw-status { min-height: 19px; margin: 12px 0 0; color: var(--orsw-muted); font-size: 11px; line-height: 1.45; }
    .orsw-status[data-kind="error"] { color: var(--orsw-danger); } .orsw-status[data-kind="success"] { color: var(--orsw-good); }
    .orsw-cost-note { display: flex; gap: 8px; align-items: center; margin-top: 16px; color: var(--orsw-dim); font-size: 10px; }
    .orsw-cost-note::before { content: "i"; display: grid; width: 17px; height: 17px; place-items: center; border: 1px solid var(--orsw-line); border-radius: 50%; color: var(--orsw-cyan); font: 800 9px/1 var(--orsw-serif); }
    .orsw-result-feed { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 8px; margin-top: 38px; }
    .orsw-result-feed > .orsw-label { grid-column: 1/-1; }
    .orsw-result-card { min-width: 0; overflow: hidden; border: 1px solid var(--orsw-line); border-radius: 11px; background: rgba(5,9,10,.66); }
    .orsw-result-card > div { padding: 9px; }
    .orsw-result-card strong, .orsw-result-card small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .orsw-result-card strong { font-size: 9px; } .orsw-result-card small { margin-top: 4px; color: var(--orsw-dim); font: 500 8px/1.3 var(--orsw-mono); }
    .orsw-page { padding: clamp(26px, 4vw, 58px); }
    .orsw-page-head { display: grid; grid-template-columns: minmax(0,1fr) auto; align-items: end; gap: 24px; margin-bottom: 31px; }
    .orsw-page-head .orsw-display { font-size: clamp(34px, 4vw, 54px); }
    .orsw-explorer-tools { display: grid; grid-template-columns: minmax(180px,2fr) repeat(4,minmax(110px,1fr)); gap: 8px; margin-bottom: 12px; }
    .orsw-filter-flags { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; margin-bottom: 18px; }
    .orsw-result-count { margin-left: auto; color: var(--orsw-dim); font: 650 10px/1 var(--orsw-mono); }
    .orsw-model-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(245px,1fr)); border-top: 1px solid var(--orsw-line); border-left: 1px solid var(--orsw-line); }
    .orsw-model-card { position: relative; min-height: 211px; padding: 21px; border-right: 1px solid var(--orsw-line); border-bottom: 1px solid var(--orsw-line); background: rgba(9,14,16,.66); }
    .orsw-model-card[data-selected="true"] { background: linear-gradient(145deg, rgba(109,216,232,.1), rgba(9,14,16,.82) 58%); box-shadow: inset 0 0 0 1px rgba(109,216,232,.5); }
    .orsw-model-card--auto { background: linear-gradient(145deg, rgba(242,183,67,.11), rgba(9,14,16,.82) 62%); }
    .orsw-model-card__top { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
    .orsw-model-card__index { color: var(--orsw-cyan); font: 800 10px/1 var(--orsw-mono); }
    .orsw-favorite { display: grid; width: 32px; height: 32px; place-items: center; border: 0; border-radius: 50%; color: var(--orsw-dim); background: transparent; font-size: 17px; cursor: pointer; }
    .orsw-favorite[aria-pressed="true"] { color: var(--orsw-saffron); }
    .orsw-model-card h3 { margin: 28px 0 7px; font: 570 20px/1.08 var(--orsw-serif); letter-spacing: -.02em; }
    .orsw-model-card__id { overflow: hidden; margin: 0; color: var(--orsw-dim); font: 500 9px/1.4 var(--orsw-mono); text-overflow: ellipsis; white-space: nowrap; }
    .orsw-badges { display: flex; flex-wrap: wrap; gap: 5px; margin: 17px 0; }
    .orsw-badge { padding: 5px 7px; border: 1px solid var(--orsw-line); border-radius: 999px; color: var(--orsw-muted); font: 650 8px/1 var(--orsw-mono); letter-spacing: .04em; text-transform: uppercase; }
    .orsw-model-card__foot { display: flex; align-items: end; justify-content: space-between; gap: 12px; margin-top: auto; }
    .orsw-price { color: var(--orsw-muted); font: 650 10px/1.3 var(--orsw-mono); }
    .orsw-tech-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); border-top: 1px solid var(--orsw-line); }
    .orsw-tech { position: relative; display: grid; grid-template-columns: 70px minmax(0,1fr); min-height: 190px; border-bottom: 1px solid var(--orsw-line); }
    .orsw-tech:nth-child(odd) { border-right: 1px solid var(--orsw-line); }
    .orsw-tech__number { display: grid; place-items: start center; padding-top: 28px; color: var(--orsw-saffron); border-right: 1px solid var(--orsw-line); font: 700 11px/1 var(--orsw-mono); }
    .orsw-tech__body { display: grid; align-content: space-between; gap: 18px; padding: 27px; }
    .orsw-tech h3 { margin: 0 0 8px; font: 550 24px/1.05 var(--orsw-serif); letter-spacing: -.025em; }
    .orsw-tech p { max-width: 40ch; margin: 0; color: var(--orsw-muted); font-size: 11px; line-height: 1.55; }
    .orsw-tech__foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
    .orsw-tech__media { color: var(--orsw-cyan); font: 750 9px/1 var(--orsw-mono); letter-spacing: .1em; text-transform: uppercase; }
    .orsw-library-head { display: flex; align-items: center; justify-content: space-between; gap: 15px; margin-bottom: 20px; }
    .orsw-segments { display: inline-flex; padding: 3px; border: 1px solid var(--orsw-line); border-radius: 10px; }
    .orsw-segments button { min-height: 32px; padding: 0 12px; border: 0; border-radius: 7px; color: var(--orsw-muted); background: transparent; font: 700 9px/1 var(--orsw-mono); cursor: pointer; text-transform: uppercase; }
    .orsw-segments button[aria-pressed="true"] { color: var(--orsw-ink); background: var(--orsw-panel-2); }
    .orsw-asset-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(190px,1fr)); gap: 10px; }
    .orsw-asset-card { position: relative; min-width: 0; overflow: hidden; border: 1px solid var(--orsw-line); border-radius: 13px; background: var(--orsw-panel); }
    .orsw-asset-card[data-selected="true"] { border-color: var(--orsw-cyan); box-shadow: inset 0 0 0 1px var(--orsw-cyan); }
    .orsw-asset-card__preview { position: relative; aspect-ratio: 4/3; overflow: hidden; background: repeating-conic-gradient(#182023 0 25%, #111719 0 50%) 50% / 16px 16px; }
    .orsw-asset-card__preview img { width: 100%; height: 100%; object-fit: cover; }
    .orsw-asset-card__drag { position: absolute; top: 8px; left: 8px; padding: 5px 7px; border: 1px solid rgba(255,255,255,.18); border-radius: 7px; color: white; background: rgba(0,0,0,.62); font: 700 8px/1 var(--orsw-mono); }
    .orsw-asset-card__body { padding: 12px; }
    .orsw-asset-card h3 { overflow: hidden; margin: 0 0 5px; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
    .orsw-asset-card p { overflow: hidden; margin: 0; color: var(--orsw-dim); font: 500 9px/1.4 var(--orsw-mono); text-overflow: ellipsis; white-space: nowrap; }
    .orsw-card-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 11px; }
    .orsw-job-list { display: grid; gap: 8px; }
    .orsw-job { display: grid; grid-template-columns: auto minmax(0,1fr) auto; gap: 11px; align-items: center; min-width: 0; padding: 13px; border: 1px solid var(--orsw-line); border-radius: 12px; background: rgba(255,255,255,.018); }
    .orsw-job__preview { width: 58px; height: 46px; object-fit: cover; border: 1px solid var(--orsw-line); border-radius: 8px; background: #080b0c; }
    .orsw-result-card .orsw-job__preview { width: 100%; height: auto; aspect-ratio: 4/3; border: 0; border-radius: 0; }
    .orsw-job__dot { width: 8px; height: 8px; border-radius: 50%; background: var(--orsw-dim); box-shadow: 0 0 0 4px rgba(255,255,255,.025); }
    .orsw-job__dot[data-state="active"] { background: var(--orsw-cyan); } .orsw-job__dot[data-state="done"] { background: var(--orsw-good); } .orsw-job__dot[data-state="warning"] { background: var(--orsw-saffron); } .orsw-job__dot[data-state="error"] { background: var(--orsw-danger); }
    .orsw-job strong, .orsw-job small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .orsw-job strong { font-size: 10px; } .orsw-job small { margin-top: 4px; color: var(--orsw-dim); font: 500 8px/1.3 var(--orsw-mono); }
    .orsw-job__cost { color: var(--orsw-muted); font: 650 9px/1 var(--orsw-mono); }
    .orsw-rail__head { display: flex; align-items: center; justify-content: space-between; min-height: 63px; padding: 0 16px; border-bottom: 1px solid var(--orsw-line); }
    .orsw-rail__head strong { font: 650 11px/1 var(--orsw-sans); }
    .orsw-rail__body { height: calc(100% - 64px); overflow: auto; padding: 11px; }
    .orsw-rail .orsw-asset-grid { grid-template-columns: 1fr; }
    .orsw-rail .orsw-asset-card__preview { aspect-ratio: 16/8; }
    .orsw-rail .orsw-asset-card__body { padding: 9px; }
    .orsw-empty { display: grid; min-height: 180px; place-items: center; padding: 24px; border: 1px dashed var(--orsw-line); border-radius: 13px; color: var(--orsw-dim); font-size: 11px; line-height: 1.55; text-align: center; }
    .orsw-warning { margin: 0 0 17px; padding: 11px 13px; border-left: 2px solid var(--orsw-saffron); color: var(--orsw-muted); background: rgba(242,183,67,.055); font-size: 10px; line-height: 1.5; }
    .orsw-toast { position: absolute; right: 24px; bottom: 24px; z-index: 4; max-width: 390px; padding: 13px 16px; border: 1px solid var(--orsw-line-strong); border-radius: 12px; color: var(--orsw-ink); background: #162023; box-shadow: 0 16px 44px rgba(0,0,0,.44); font-size: 11px; line-height: 1.45; }
    .orsw-toast[data-kind="error"] { border-color: rgba(255,141,128,.55); } .orsw-toast[data-kind="success"] { border-color: rgba(113,215,170,.55); }
    #${LAUNCHER_ID} { position: fixed; right: 22px; bottom: 88px; z-index: 9997; display: grid; grid-template-columns: auto 1fr; align-items: center; gap: 10px; min-height: 49px; padding: 7px 15px 7px 8px; border: 1px solid rgba(109,216,232,.42); border-radius: 15px; color: #f4f1e8; background: #0d1417; box-shadow: 0 14px 42px rgba(0,0,0,.4); cursor: pointer; text-align: left; }
    #${LAUNCHER_ID}::before { content: "OR"; display: grid; width: 34px; height: 34px; place-items: center; border-radius: 10px; color: #071013; background: #6dd8e8; font: 850 10px/1 ui-monospace,monospace; }
    #${LAUNCHER_ID} span { display: block; color: #6dd8e8; font: 750 8px/1 ui-monospace,monospace; letter-spacing: .12em; text-transform: uppercase; } #${LAUNCHER_ID} strong { display: block; margin-top: 4px; font: 650 11px/1 system-ui,sans-serif; }
    .orsw-editor { position: fixed; inset: 0; z-index: 100040; display: grid; grid-template-rows: auto minmax(0,1fr) auto; color: var(--orsw-ink); background: var(--orsw-black); }
    .orsw-editor__bar { display: grid; grid-template-columns: minmax(180px,1fr) auto minmax(180px,1fr); align-items: center; min-height: 68px; padding: 0 18px; border-bottom: 1px solid var(--orsw-line); background: #0b0f11; }
    .orsw-editor__title { min-width: 0; } .orsw-editor__title strong, .orsw-editor__title small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .orsw-editor__title strong { font: 550 17px/1.1 var(--orsw-serif); } .orsw-editor__title small { margin-top: 5px; color: var(--orsw-muted); font: 600 8px/1 var(--orsw-mono); letter-spacing: .09em; text-transform: uppercase; }
    .orsw-editor__tools { display: flex; gap: 4px; padding: 4px; border: 1px solid var(--orsw-line); border-radius: 12px; }
    .orsw-editor__tools button { min-height: 34px; padding: 0 12px; border: 0; border-radius: 8px; color: var(--orsw-muted); background: transparent; font: 700 9px/1 var(--orsw-mono); cursor: pointer; text-transform: uppercase; }
    .orsw-editor__tools button[aria-pressed="true"] { color: var(--orsw-black); background: var(--orsw-cyan); }
    .orsw-editor__bar-actions { display: flex; justify-content: flex-end; gap: 8px; }
    .orsw-editor__body { display: grid; grid-template-columns: 220px minmax(0,1fr) 230px; min-height: 0; }
    .orsw-editor__side { min-height: 0; overflow: auto; padding: 18px; border-right: 1px solid var(--orsw-line); background: #0c1113; }
    .orsw-editor__side:last-child { border-right: 0; border-left: 1px solid var(--orsw-line); }
    .orsw-editor__side h3 { margin: 0 0 15px; font: 550 19px/1 var(--orsw-serif); }
    .orsw-editor__stage-wrap { display: grid; min-width: 0; min-height: 0; place-items: center; overflow: auto; padding: 28px; background: radial-gradient(circle, rgba(255,255,255,.045) 1px, transparent 1px) 0 0/22px 22px, #080b0c; }
    .orsw-editor__stage { position: relative; width: min(100%, 1000px); max-height: 100%; overflow: hidden; border: 1px solid var(--orsw-line-strong); background: repeating-conic-gradient(#1b2224 0 25%, #101517 0 50%) 50%/22px 22px; box-shadow: 0 25px 80px rgba(0,0,0,.5); touch-action: none; }
    .orsw-editor__stage canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
    .orsw-layer-list { display: grid; gap: 6px; }
    .orsw-layer { display: grid; grid-template-columns: auto minmax(0,1fr) auto; gap: 8px; align-items: center; padding: 9px; border: 1px solid var(--orsw-line); border-radius: 9px; background: rgba(255,255,255,.018); }
    .orsw-layer[data-active="true"] { border-color: rgba(109,216,232,.5); background: rgba(109,216,232,.055); }
    .orsw-layer button { overflow: hidden; border: 0; color: var(--orsw-ink); background: transparent; font-size: 10px; text-align: left; text-overflow: ellipsis; white-space: nowrap; cursor: pointer; }
    .orsw-layer input { accent-color: var(--orsw-cyan); }
    .orsw-editor__controls { display: grid; gap: 18px; } .orsw-editor__controls section { padding-bottom: 17px; border-bottom: 1px solid var(--orsw-line); }
    .orsw-editor__controls h4 { margin: 0 0 7px; color: var(--orsw-ink); font-size: 10px; } .orsw-editor__controls p { margin: 0 0 10px; color: var(--orsw-dim); font-size: 9px; line-height: 1.45; }
    .orsw-editor__footer { display: flex; align-items: center; justify-content: space-between; gap: 15px; min-height: 64px; padding: 0 18px; border-top: 1px solid var(--orsw-line); background: #0b0f11; }
    .orsw-editor__footer p { margin: 0; color: var(--orsw-muted); font-size: 10px; }
    .orsw-editor__footer-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
    .orsw-upload { position: relative; overflow: hidden; } .orsw-upload input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
    .orsw-icon-label { display: inline-flex; align-items: center; justify-content: center; gap: 7px; } .orsw-icon { font-family: var(--orsw-mono); }
    #${WORKSPACE_ID} :focus-visible, .orsw-editor :focus-visible, #${LAUNCHER_ID}:focus-visible { outline: 3px solid var(--orsw-focus); outline-offset: 3px; }
    @media (max-width: 1060px) {
      .orsw-header { grid-template-columns: minmax(180px,1fr) auto auto; } .orsw-nav button { min-width: auto; padding: 0 10px; }
      .orsw-body { grid-template-columns: minmax(0,1fr) 280px; } .orsw-create { grid-template-columns: 1fr; } .orsw-create__brief { border-right: 0; border-bottom: 1px solid var(--orsw-line); } .orsw-create__brief::after { display: none; }
      .orsw-editor__body { grid-template-columns: 155px minmax(0,1fr) 170px; }
    }
    @media (max-width: 780px) {
      #${WORKSPACE_ID} { padding: 0; } .orsw-shell { width: 100%; height: 100%; border: 0; border-radius: 0; }
      .orsw-header { grid-template-columns: 1fr auto; min-height: 64px; } .orsw-brand { padding: 0 14px; } .orsw-brand small { display: none; }
      .orsw-nav { grid-column: 1/-1; grid-row: 2; min-height: 48px; overflow-x: auto; border-top: 1px solid var(--orsw-line); } .orsw-nav button { flex: 1 0 auto; }
      .orsw-header__actions { padding: 0 10px; } .orsw-media-switch { display: none; }
      .orsw-body { grid-template-columns: 1fr; } .orsw-rail { display: none; }
      .orsw-create__brief, .orsw-compose, .orsw-page { padding: 25px 18px; } .orsw-grid-fields, .orsw-explorer-tools { grid-template-columns: 1fr 1fr; }
      .orsw-ref-row { grid-template-columns: 52px minmax(0,1fr) auto; } .orsw-ref-row__role { grid-column: 1/-1; } .orsw-ref-evidence { grid-template-columns: 1fr; } .orsw-ref-pane__stage { min-height: 220px; }
      .orsw-tech-grid { grid-template-columns: 1fr; } .orsw-tech:nth-child(odd) { border-right: 0; }
      .orsw-editor { overflow: auto; }
      .orsw-editor__bar { grid-template-columns: 1fr auto; position: sticky; top: 0; z-index: 2; } .orsw-editor__tools { grid-column: 1/-1; grid-row: 2; margin: 8px 0; overflow-x: auto; } .orsw-editor__body { grid-template-columns: 1fr; overflow: visible; } .orsw-editor__side { display: block; max-height: 260px; border: 0; border-bottom: 1px solid var(--orsw-line); } .orsw-editor__side:last-child { display: block; border: 0; border-top: 1px solid var(--orsw-line); } .orsw-editor__stage-wrap { min-height: 58vh; } .orsw-editor__footer { position: sticky; bottom: 0; z-index: 2; } .orsw-editor__footer p { display: none; }
    }
    @media (max-width: 520px) { .orsw-actions, .orsw-grid-fields, .orsw-explorer-tools, .orsw-result-feed, .orsw-ref-journey { grid-template-columns: 1fr; } .orsw-page-head { grid-template-columns: 1fr; } .orsw-model-grid, .orsw-asset-grid { grid-template-columns: 1fr; } .orsw-tech { grid-template-columns: 48px minmax(0,1fr); } .orsw-ref-row { grid-template-columns: 48px minmax(0,1fr); } .orsw-ref-row__actions { grid-column: 1/-1; grid-template-columns: repeat(4,minmax(44px,1fr)); } .orsw-ref-dialog__foot { align-items: stretch; flex-direction: column; } .orsw-ref-dialog__actions { display: grid; grid-template-columns: 1fr; } }
    @media (prefers-reduced-motion: no-preference) {
      #${WORKSPACE_ID} { animation: orsw-fade 150ms ease-out; } .orsw-shell { animation: orsw-rise 230ms cubic-bezier(.2,.8,.2,1); }
      .orsw-primary, .orsw-model-card, .orsw-asset-card { transition: border-color 130ms ease, background 130ms ease, transform 130ms ease, filter 130ms ease; }
    }
    @keyframes orsw-fade { from { opacity: 0; } } @keyframes orsw-rise { from { opacity: 0; transform: translateY(13px) scale(.99); } }
    @media (forced-colors: active) { .orsw-shell, .orsw-primary, .orsw-secondary, .orsw-input, .orsw-select, .orsw-textarea, .orsw-model-card, .orsw-asset-card, .orsw-ref-inspector, .orsw-ref-row, .orsw-ref-dialog, .orsw-ref-step { border: 2px solid ButtonText; } }
  `;
  document.head.append(style);
}

async function readJson(response) {
  let payload;
  try {
    payload = await response.json();
  } catch {
    payload = {};
  }
  if (!response.ok || payload?.ok === false) {
    const error = new Error(
      payload?.error || `${response.status} ${response.statusText}`,
    );
    error.status = response.status;
    error.payload = payload;
    throw error;
  }
  return payload;
}

function apiRequest(path, options = {}) {
  if (api?.fetchApi) return api.fetchApi(`${API_ROOT}${path}`, options);
  return window.fetch(`${API_ROOT}${path}`, options);
}

async function getJson(path, options = {}) {
  return readJson(await apiRequest(path, { cache: "no-store", ...options }));
}

function assetId(asset) {
  return String(asset?.asset_id ?? asset?.id ?? "");
}

function assetName(asset) {
  return String(
    asset?.name ?? asset?.filename ?? `Asset ${assetId(asset).slice(0, 8)}`,
  );
}

function selectedAssetsInOrder() {
  return itemsInSelectionOrder(state.assets, state.selectedAssets, assetId);
}

function referenceStateKey(asset, media = state.media) {
  return `${media}:${assetId(asset)}`;
}

function referenceRole(asset, media = state.media) {
  return String(
    state.referenceRoles[referenceStateKey(asset, media)] ?? "auto",
  );
}

function stripRoleInstructions(media, prompt) {
  let text = String(prompt ?? "");
  const prefix = `${media}:`;
  for (const [key, instruction] of Object.entries(
    state.referenceRoleInstructions,
  )) {
    if (!key.startsWith(prefix) || !instruction) continue;
    text = text.replaceAll(instruction, "");
  }
  return text.replace(/\n{3,}/g, "\n\n").trim();
}

function syncReferenceRoleInstructions(media = state.media) {
  const base = stripRoleInstructions(media, state.prompt[media]);
  for (const key of Object.keys(state.referenceRoleInstructions)) {
    if (key.startsWith(`${media}:`))
      delete state.referenceRoleInstructions[key];
  }
  const instructions = [];
  selectedAssetsInOrder().forEach((asset, index) => {
    const key = referenceStateKey(asset, media);
    const instruction = referenceRoleInstruction(
      media,
      index + 1,
      referenceRole(asset, media),
    );
    if (!instruction) return;
    state.referenceRoleInstructions[key] = instruction;
    instructions.push(instruction);
  });
  state.prompt[media] = [base, ...instructions].filter(Boolean).join("\n");
}

function removeSelectedAsset(asset) {
  const id = assetId(asset);
  state.selectedAssets.delete(id);
  for (const media of ["image", "video"]) {
    const key = `${media}:${id}`;
    const instruction = state.referenceRoleInstructions[key];
    if (instruction)
      state.prompt[media] = String(state.prompt[media] ?? "")
        .replaceAll(instruction, "")
        .replace(/\n{3,}/g, "\n\n")
        .trim();
    delete state.referenceRoleInstructions[key];
    delete state.referenceRoles[key];
  }
  syncReferenceRoleInstructions();
}

function moveSelectedReference(fromIndex, toIndex) {
  state.selectedAssets = new Set(
    reorderSelection(state.selectedAssets, fromIndex, toIndex),
  );
  syncReferenceRoleInstructions();
  const moved = selectedAssetsInOrder()[toIndex];
  setActionMessage(
    `${assetName(moved)} is now Reference ${toIndex + 1}. Prompt role guidance was updated.`,
    "status",
    false,
  );
  renderMain();
  renderRail();
}

function setReferenceRole(asset, role) {
  state.referenceRoles[referenceStateKey(asset)] = String(role || "auto");
  syncReferenceRoleInstructions();
  renderMain();
}

function insertReferenceMention(index) {
  const prompt = document.getElementById(`orsw-prompt-${state.media}`);
  const mention =
    state.media === "image" ? referenceToken(index) : `Reference ${index}`;
  if (!prompt) return;
  const start = Number.isInteger(prompt.selectionStart)
    ? prompt.selectionStart
    : prompt.value.length;
  const end = Number.isInteger(prompt.selectionEnd)
    ? prompt.selectionEnd
    : start;
  const before = prompt.value.slice(0, start);
  const after = prompt.value.slice(end);
  const lead = before && !/\s$/.test(before) ? " " : "";
  const trail = after && !/^\s/.test(after) ? " " : "";
  prompt.value = `${before}${lead}${mention}${trail}${after}`;
  state.prompt[state.media] = prompt.value;
  const cursor = before.length + lead.length + mention.length + trail.length;
  prompt.focus();
  prompt.setSelectionRange(cursor, cursor);
  renderMain();
  requestAnimationFrame(() => {
    const updated = document.getElementById(`orsw-prompt-${state.media}`);
    updated?.focus();
    updated?.setSelectionRange?.(cursor, cursor);
  });
}

function assetImageUrl(asset) {
  return `${API_ROOT}/assets/${encodeURIComponent(assetId(asset))}/image`;
}

function jobArtifactUrl(job) {
  return `${API_ROOT}/jobs/${encodeURIComponent(String(job?.local_job_id ?? ""))}/artifact`;
}

function modelsForMedia(media = state.media) {
  return state.catalogue[media] ?? [];
}

function modelId(model) {
  return String(model?.id ?? model?.model_id ?? "");
}

function modelName(model) {
  return String(model?.name ?? modelId(model) ?? "Unnamed model");
}

function architectureModalities(model, direction = "input") {
  const architecture = model?.architecture ?? {};
  const direct =
    architecture[`${direction}_modalities`] ??
    model?.[`${direction}_modalities`] ??
    [];
  return new Set(
    Array.isArray(direct)
      ? direct.map((value) => String(value).toLowerCase())
      : [],
  );
}

function parameterSpec(model, key) {
  return model?.supported_parameters?.[key] ?? model?.parameters?.[key] ?? null;
}

function enumValues(model, ...keys) {
  for (const key of keys) {
    const direct = model?.[key];
    if (Array.isArray(direct) && direct.length) return direct.map(String);
    const spec = parameterSpec(model, key.replace(/^supported_/, ""));
    if (Array.isArray(spec)) return spec.map(String);
    const values = spec?.values ?? spec?.options ?? spec?.enum;
    if (Array.isArray(values) && values.length) return values.map(String);
  }
  return [];
}

function supportsReferences(model) {
  const modalities = architectureModalities(model);
  return (
    modalities.has("image") ||
    Boolean(parameterSpec(model, "input_references")) ||
    Boolean(parameterSpec(model, "reference_images")) ||
    enumValues(model, "supported_frame_images", "supported_frame_types")
      .length > 0
  );
}

function supportsAudioInput(model) {
  return architectureModalities(model).has("audio");
}

function supportsGeneratedAudio(model) {
  return (
    architectureModalities(model, "output").has("audio") ||
    Boolean(model?.supports_audio) ||
    model?.generate_audio === true
  );
}

function isFastModel(model) {
  const haystack =
    `${modelName(model)} ${modelId(model)} ${model?.description ?? ""}`.toLowerCase();
  return (
    /\b(fast|flash|turbo|lite|speed)\b/.test(haystack) ||
    Number(model?.latency_seconds ?? Infinity) <= 10
  );
}

function maxResolution(model) {
  const values = enumValues(model, "supported_resolutions", "resolution");
  const numbers = values.map((value) => {
    const match = String(value)
      .toUpperCase()
      .match(/([0-9.]+)\s*K/);
    if (match) return Number(match[1]) * 1000;
    const dimensions = String(value).match(/(\d+)\s*[X×]\s*(\d+)/i);
    return dimensions
      ? Math.max(Number(dimensions[1]), Number(dimensions[2]))
      : 0;
  });
  return Math.max(0, ...numbers);
}

function durationValues(model) {
  return enumValues(model, "supported_durations", "duration")
    .map(Number)
    .filter(Number.isFinite);
}

function pricingEntries(model) {
  const direct = Array.isArray(model?.pricing) ? model.pricing : [];
  const endpoints =
    model?.endpoint_details?.endpoints ?? model?.endpoints ?? [];
  const nested = Array.isArray(endpoints)
    ? endpoints.flatMap((endpoint) =>
        Array.isArray(endpoint?.pricing) ? endpoint.pricing : [],
      )
    : [];
  const skus = Object.entries(model?.pricing_skus ?? {}).map(([key, raw]) => ({
    billable: key
      .replace(/^cents_per_/, "")
      .replace(/^minimum_cents_per_/, "minimum ")
      .replaceAll("_", " "),
    cost_usd: Number(raw) / (key.includes("cents") ? 100 : 1),
    unit: key.includes("second")
      ? "second"
      : key.includes("generation")
        ? "generation"
        : key.includes("image")
          ? "image"
          : "unit",
    preferred_summary:
      key.startsWith("cents_per_") || key.startsWith("minimum_cents_per_"),
  }));
  return [...skus, ...direct, ...nested].filter(
    (item) => item && Number.isFinite(Number(item.cost_usd ?? item.price)),
  );
}

function primaryPricingEntries(model) {
  const entries = pricingEntries(model);
  const video =
    architectureModalities(model, "output").has("video") ||
    durationValues(model).length > 0;
  const primary = entries.filter((entry) => {
    const billable = String(entry.billable ?? "").toLowerCase();
    if (/reference|input/.test(billable)) return false;
    return video
      ? /duration|video|generation/.test(billable)
      : /output.?image|generation|megapixel/.test(billable);
  });
  return primary.length
    ? primary
    : entries.filter(
        (entry) => !/reference|input/i.test(String(entry.billable ?? "")),
      );
}

function priceSummary(model) {
  const entries = primaryPricingEntries(model);
  if (!entries.length) return "Price shown by OpenRouter at run time";
  const entry = entries.reduce((best, current) =>
    Number(current.cost_usd ?? current.price) <
    Number(best.cost_usd ?? best.price)
      ? current
      : best,
  );
  const price = Number(entry.cost_usd ?? entry.price);
  const billable = String(entry.billable ?? "").replaceAll("_", " ");
  const rawUnit = String(entry.unit ?? "unit").replaceAll("_", " ");
  const unit =
    billable === "duration seconds"
      ? "video second"
      : billable && rawUnit === "token"
        ? `${billable} token`
        : rawUnit;
  if (!Number.isFinite(price)) return "Live pricing";
  const digits = price < 0.001 ? 6 : price < 0.1 ? 4 : 2;
  return `from $${price.toFixed(digits).replace(/0+$/, "").replace(/\.$/, "")} / ${unit}`;
}

function capabilityBadges(model) {
  const badges = [];
  if (supportsReferences(model)) badges.push("references");
  if (supportsGeneratedAudio(model)) badges.push("native audio");
  else if (supportsAudioInput(model)) badges.push("audio reference");
  if (isFastModel(model)) badges.push("fast");
  const resolutions = enumValues(model, "supported_resolutions", "resolution");
  if (resolutions.length) badges.push(resolutions.at(-1));
  const durations = durationValues(model);
  if (durations.length) badges.push(`${Math.max(...durations)} sec`);
  const ratios = enumValues(model, "supported_aspect_ratios", "aspect_ratio");
  if (ratios.length) badges.push(`${ratios.length} formats`);
  return badges.slice(0, 4);
}

function byId(media, id) {
  return (
    (state.catalogue[media] ?? []).find((model) => modelId(model) === id) ??
    null
  );
}

function autoModel(media = state.media) {
  const format = state.format[media];
  const technique = state.techniques.find(
    (item) => item.id === state.activeTechnique,
  );
  const hasReferences = state.selectedAssets.size > 0;
  const models = modelsForMedia(media).filter((model) => !model?.deprecated);
  return (
    models
      .map((model, index) => {
        let score = Math.max(0, 20 - index * 0.04);
        const haystack =
          `${modelName(model)} ${modelId(model)} ${model?.description ?? ""}`.toLowerCase();
        if (hasReferences) score += supportsReferences(model) ? 38 : -80;
        if (
          technique?.tags?.some((tag) =>
            haystack.includes(String(tag).toLowerCase()),
          )
        )
          score += 18;
        if (technique?.tags?.includes("fast") && isFastModel(model))
          score += 25;
        const ratios = enumValues(
          model,
          "supported_aspect_ratios",
          "aspect_ratio",
        );
        if (!ratios.length || ratios.includes(String(format.aspect_ratio)))
          score += 8;
        else score -= 120;
        if (media === "video") {
          const durations = durationValues(model);
          if (!durations.length || durations.includes(Number(format.duration)))
            score += 8;
          else score -= 120;
          const resolutions = enumValues(
            model,
            "supported_resolutions",
            "resolution",
          );
          if (
            !resolutions.length ||
            resolutions.includes(String(format.resolution))
          )
            score += 8;
          else score -= 120;
        } else {
          const resolutions = enumValues(
            model,
            "supported_resolutions",
            "resolution",
          );
          if (
            !resolutions.length ||
            resolutions.includes(String(format.resolution))
          )
            score += 6;
          else score -= 80;
          const formats = enumValues(
            model,
            "output_format",
            "supported_output_formats",
          );
          if (formats.length)
            score += formats.includes(String(format.output_format)) ? 5 : -45;
        }
        if (
          /seedance-2\.0-fast|hailuo-3|nano-banana.*pro|gpt-image-2/.test(
            haystack,
          )
        )
          score += 12;
        return { model, score };
      })
      .sort((a, b) => b.score - a.score)[0]?.model ?? null
  );
}

function selectedModelRecord(media = state.media) {
  const selection = state.selectedModel[media];
  return selection === "auto" ? autoModel(media) : byId(media, selection);
}

function syncFormatToModel(media = state.media) {
  const model = selectedModelRecord(media);
  if (!model) return;
  const format = state.format[media];
  const ratios = enumValues(model, "supported_aspect_ratios", "aspect_ratio");
  if (ratios.length && !ratios.includes(String(format.aspect_ratio)))
    format.aspect_ratio = ratios[0];
  const resolutions = enumValues(model, "supported_resolutions", "resolution");
  if (resolutions.length && !resolutions.includes(String(format.resolution)))
    format.resolution = resolutions[0];
  const durations = durationValues(model);
  if (
    media === "video" &&
    durations.length &&
    !durations.includes(Number(format.duration))
  )
    format.duration = durations[0];
}

function rememberModel(id) {
  if (!id || id === "auto") return;
  state.recents = [id, ...state.recents.filter((value) => value !== id)].slice(
    0,
    12,
  );
  storeArray(RECENTS_KEY, state.recents);
}

function setActionMessage(message, kind = "status", render = true) {
  state.actionMessage = String(message ?? "");
  state.actionKind = kind;
  const existing = document.querySelector(
    `#${WORKSPACE_ID} [data-action-status]`,
  );
  if (existing) {
    existing.textContent = state.actionMessage;
    existing.dataset.kind = kind;
    existing.setAttribute("role", kind === "error" ? "alert" : "status");
  } else if (render && state.open) renderMain();
}

function toast(message, kind = "status") {
  const shell = document.querySelector(`#${WORKSPACE_ID} .orsw-shell`);
  if (!shell) return;
  shell.querySelector(".orsw-toast")?.remove();
  const note = dom("div", {
    className: "orsw-toast",
    dataset: { kind },
    role: kind === "error" ? "alert" : "status",
    text: message,
  });
  shell.append(note);
  window.setTimeout(() => note.remove(), 5200);
}

async function loadCatalogue() {
  const payload = await getJson("/catalog");
  state.catalogue.image = Array.isArray(payload.images) ? payload.images : [];
  state.catalogue.video = Array.isArray(payload.videos) ? payload.videos : [];
  syncFormatToModel("image");
  syncFormatToModel("video");
}

async function loadJobs() {
  const payload = await getJson("/jobs?limit=100");
  state.jobs = Array.isArray(payload.jobs) ? payload.jobs : [];
  if (state.referenceInspector) renderReferenceInspectorDialog();
}

async function loadAssets() {
  const payload = await getJson("/assets?limit=100");
  state.assets = Array.isArray(payload.assets) ? payload.assets : [];
  const validIds = new Set(state.assets.map(assetId));
  state.selectedAssets = new Set(
    [...state.selectedAssets].filter((id) => validIds.has(id)),
  );
  for (const key of Object.keys(state.referenceRoles)) {
    const id = key.slice(key.indexOf(":") + 1);
    if (!validIds.has(id)) delete state.referenceRoles[key];
  }
  for (const key of Object.keys(state.referenceRoleInstructions)) {
    const id = key.slice(key.indexOf(":") + 1);
    if (!validIds.has(id)) {
      const media = key.slice(0, key.indexOf(":"));
      const instruction = state.referenceRoleInstructions[key];
      state.prompt[media] = String(state.prompt[media] ?? "")
        .replaceAll(instruction, "")
        .replace(/\n{3,}/g, "\n\n")
        .trim();
      delete state.referenceRoleInstructions[key];
    }
  }
}

function normalizeTechnique(item, index) {
  const media =
    String(item?.media ?? item?.media_type ?? "image").toLowerCase() === "video"
      ? "video"
      : "image";
  return {
    id: String(item?.id ?? item?.technique_id ?? `catalogue-${index}`),
    number: String(item?.number ?? index + 1).padStart(2, "0"),
    name: String(item?.name ?? item?.title ?? `Technique ${index + 1}`),
    title: String(item?.title ?? item?.name ?? `Technique ${index + 1}`),
    description: String(
      item?.description ??
        item?.summary ??
        "An editable starting point for a new generation.",
    ),
    prompt: String(item?.prompt ?? item?.prompt_template ?? ""),
    media,
    aspect_ratio: item?.aspect_ratio ?? item?.defaults?.aspect_ratio,
    resolution: item?.resolution ?? item?.defaults?.resolution,
    duration: item?.duration ?? item?.defaults?.duration,
    model: item?.model ?? item?.model_id ?? item?.defaults?.model,
    reference_mode: item?.reference_mode ?? item?.defaults?.reference_mode,
    tags: Array.isArray(item?.tags)
      ? item.tags.map(String)
      : Array.isArray(item?.capability_tags)
        ? item.capability_tags.map(String)
        : [],
    badge: String(item?.badge ?? "Recipe"),
    category: String(item?.category ?? "studio"),
    required_inputs: Array.isArray(item?.required_inputs)
      ? item.required_inputs
      : [],
    optional_inputs: Array.isArray(item?.optional_inputs)
      ? item.optional_inputs
      : [],
    defaults:
      item?.defaults && typeof item.defaults === "object"
        ? item.defaults
        : { inputs: {}, settings: {} },
    graph: item?.graph && typeof item.graph === "object" ? item.graph : null,
  };
}

async function loadTechniques() {
  const payload = await getJson("/techniques");
  const supplied = Array.isArray(payload.techniques)
    ? payload.techniques.map(normalizeTechnique)
    : [];
  state.techniques = supplied.length ? supplied : BUILTIN_TECHNIQUES;
}

async function loadWorkspaceData({ quiet = false } = {}) {
  if (!quiet) {
    state.loading = true;
    state.loadErrors = [];
    renderMain();
    renderRail();
  }
  const tasks = [
    ["model catalogue", loadCatalogue],
    ["job history", loadJobs],
    ["asset library", loadAssets],
    ["techniques", loadTechniques],
  ];
  const results = await Promise.allSettled(tasks.map(([, task]) => task()));
  const errors = [];
  results.forEach((result, index) => {
    if (result.status === "rejected")
      errors.push(
        `${tasks[index][0]}: ${result.reason?.message ?? "unavailable"}`,
      );
  });
  state.loading = false;
  state.loadErrors = errors;
  if (state.open) {
    renderMain();
    renderRail();
    renderHeader();
  }
}

function focusableElements(root) {
  return [
    ...root.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  ].filter(
    (element) =>
      !element.hidden &&
      element.offsetParent !== null &&
      !element.closest("[inert]"),
  );
}

function closeWorkspace() {
  if (state.referenceInspector) {
    closeReferenceInspector();
    return;
  }
  if (state.editor) {
    closeEditor();
    return;
  }
  const overlay = document.getElementById(WORKSPACE_ID);
  if (!overlay) return;
  overlay.remove();
  state.open = false;
  window.clearInterval(state.jobsTimer);
  state.jobsTimer = null;
  state.returnFocus?.focus?.();
  state.returnFocus = null;
}

function handleWorkspaceKeys(event) {
  if (event.key === "Escape") {
    event.preventDefault();
    closeWorkspace();
    return;
  }
  if (event.key !== "Tab") return;
  const root = document.getElementById(WORKSPACE_ID);
  if (!root) return;
  const focusable = focusableElements(root);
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
}

function mediaSwitch() {
  const wrap = dom("div", {
    className: "orsw-media-switch",
    ariaLabel: "Generation type",
  });
  for (const media of ["image", "video"]) {
    wrap.append(
      button(
        media,
        "",
        () => {
          state.media = media;
          const active = state.techniques.find(
            (item) => item.id === state.activeTechnique,
          );
          if (active && ![media, "mixed"].includes(active.media)) {
            state.activeTechnique = null;
            state.techniqueInputs = {};
            state.techniqueSettings = {};
          }
          syncFormatToModel(media);
          renderHeader();
          renderMain();
        },
        { ariaPressed: String(state.media === media) },
      ),
    );
  }
  return wrap;
}

function renderHeader() {
  const header = document.querySelector(
    `#${WORKSPACE_ID} [data-workspace-header]`,
  );
  if (!header) return;
  const brand = dom(
    "div",
    { className: "orsw-brand" },
    dom("span", { className: "orsw-brand__mark", text: "OR" }),
    dom(
      "span",
      {},
      dom("strong", { text: "OpenRouter Studio" }),
      dom("small", { text: "Creative desk / ComfyUI" }),
    ),
  );
  const nav = dom("nav", {
    className: "orsw-nav",
    ariaLabel: "Studio sections",
    role: "tablist",
  });
  for (const [id, label] of [
    ["create", "Create"],
    ["models", "Models"],
    ["techniques", "Techniques"],
    ["library", "Library"],
  ]) {
    nav.append(
      button(
        label,
        "",
        () => {
          state.tab = id;
          renderHeader();
          renderMain();
        },
        { role: "tab", ariaSelected: String(state.tab === id) },
      ),
    );
  }
  const actions = dom(
    "div",
    { className: "orsw-header__actions" },
    mediaSwitch(),
    button("×", "orsw-close", closeWorkspace, {
      ariaLabel: "Close OpenRouter Studio",
    }),
  );
  header.replaceChildren(brand, nav, actions);
}

function renderMain() {
  const main = document.querySelector(`#${WORKSPACE_ID} [data-workspace-main]`);
  if (!main) return;
  if (state.loading && !modelsForMedia().length) {
    main.replaceChildren(
      dom(
        "div",
        { className: "orsw-page" },
        dom("p", { className: "orsw-kicker", text: "Opening the desk" }),
        dom("h1", { className: "orsw-display", text: "Loading your studio…" }),
        dom("p", {
          className: "orsw-deck",
          text: "Reading the local catalogue, job ledger, techniques, and reusable assets.",
        }),
      ),
    );
    return;
  }
  const renderer =
    {
      create: renderCreatePage,
      models: renderModelsPage,
      techniques: renderTechniquesPage,
      library: renderLibraryPage,
    }[state.tab] ?? renderCreatePage;
  main.replaceChildren(renderer());
}

function renderRail() {
  const rail = document.querySelector(`#${WORKSPACE_ID} [data-workspace-rail]`);
  if (!rail) return;
  const head = dom(
    "div",
    { className: "orsw-rail__head" },
    dom("strong", { text: "Job & Asset Center" }),
    segmentedControl(
      [
        ["jobs", "Jobs"],
        ["assets", "Assets"],
      ],
      state.rail,
      (value) => {
        state.rail = value;
        renderRail();
      },
    ),
  );
  const body = dom("div", { className: "orsw-rail__body" });
  if (state.rail === "jobs")
    body.append(renderJobList(state.jobs.slice(0, 20), true));
  else body.append(renderAssetGrid(state.assets.slice(0, 30), true));
  rail.replaceChildren(head, body);
}

function segmentedControl(options, value, onChange) {
  const wrap = dom("div", { className: "orsw-segments" });
  for (const [id, label] of options) {
    wrap.append(
      button(label, "", () => onChange(id), {
        ariaPressed: String(id === value),
      }),
    );
  }
  return wrap;
}

async function openWorkspace(trigger = document.activeElement) {
  injectStyles();
  const existing = document.getElementById(WORKSPACE_ID);
  if (existing) {
    existing.querySelector("button, textarea, input")?.focus();
    return;
  }
  state.open = true;
  state.returnFocus = trigger;
  const overlay = dom("div", { id: WORKSPACE_ID, role: "presentation" });
  const shell = dom(
    "section",
    {
      className: "orsw-shell",
      role: "dialog",
      ariaModal: "true",
      ariaLabel: "OpenRouter Studio workspace",
    },
    dom("header", {
      className: "orsw-header",
      dataset: { workspaceHeader: "" },
    }),
    dom(
      "div",
      { className: "orsw-body" },
      dom("main", { className: "orsw-main", dataset: { workspaceMain: "" } }),
      dom("aside", {
        className: "orsw-rail",
        dataset: { workspaceRail: "" },
        ariaLabel: "Job and asset center",
      }),
    ),
  );
  overlay.append(shell);
  overlay.addEventListener("mousedown", (event) => {
    if (event.target === overlay) closeWorkspace();
  });
  overlay.addEventListener("dragover", (event) => {
    const overDeskBackdrop = event.target === overlay;
    if (
      overDeskBackdrop &&
      [...(event.dataTransfer?.types ?? [])].includes(ASSET_DRAG_TYPE)
    ) {
      event.preventDefault();
      event.dataTransfer.dropEffect = "copy";
    }
  });
  overlay.addEventListener("drop", (event) => {
    if (event.target === overlay) void handleAssetCanvasDrop(event);
  });
  overlay.addEventListener("keydown", handleWorkspaceKeys);
  document.body.append(overlay);
  renderHeader();
  renderMain();
  renderRail();
  requestAnimationFrame(() =>
    overlay.querySelector("textarea, button")?.focus(),
  );
  void loadWorkspaceData();
  state.jobsTimer = window.setInterval(async () => {
    if (!state.open || document.hidden) return;
    try {
      await loadJobs();
      renderRail();
      if (state.tab === "library") renderMain();
    } catch {
      // A temporary poll failure should not interrupt an active creative session.
    }
  }, 10000);
}

function pageHeading(kicker, title, description, id = undefined) {
  return dom(
    "div",
    {},
    dom("p", { className: "orsw-kicker", text: kicker }),
    dom("h1", { className: "orsw-display", id, text: title }),
    dom("p", { className: "orsw-deck", text: description }),
  );
}

function warningBlock() {
  if (!state.loadErrors.length) return null;
  return dom("p", {
    className: "orsw-warning",
    role: "status",
    text: `Some local studio services are not ready: ${state.loadErrors.join(" · ")}. You can still open a configured node on the ComfyUI canvas. Restart ComfyUI after updating the node pack if these services were just installed.`,
  });
}

function selectControl(
  label,
  values,
  current,
  onChange,
  { id, disabled = false } = {},
) {
  const select = dom("select", {
    className: "orsw-select",
    id,
    disabled,
    onChange: (event) => onChange(event.target.value),
  });
  for (const value of values) {
    const item = typeof value === "object" ? value : { value, label: value };
    select.append(
      dom("option", {
        value: item.value,
        text: item.label,
        selected: String(item.value) === String(current),
      }),
    );
  }
  return dom(
    "div",
    { className: "orsw-format" },
    dom("label", { className: "orsw-label", for: id, text: label }),
    select,
  );
}

function formatOptions(media) {
  const model = selectedModelRecord(media);
  const union = (getter, fallback) => {
    if (model) {
      const values = getter(model);
      if (values.length) return values;
    }
    if (state.selectedModel[media] === "auto") {
      const values = [...new Set(modelsForMedia(media).flatMap(getter))];
      if (values.length) return values;
    }
    return fallback;
  };
  return {
    ratios: union(
      (item) => enumValues(item, "supported_aspect_ratios", "aspect_ratio"),
      ["1:1", "4:5", "16:9", "9:16"],
    ),
    resolutions: union(
      (item) => enumValues(item, "supported_resolutions", "resolution"),
      media === "image" ? ["1K", "2K"] : ["720p", "1080p"],
    ),
    durations: union((item) => durationValues(item), [5, 10]),
    formats: union(
      (item) => enumValues(item, "output_format", "supported_output_formats"),
      ["png", "jpeg", "webp"],
    ),
  };
}

function modelReferenceLimit(model, media = state.media) {
  if (!model) return 0;
  const candidates = [
    parameterSpec(model, "input_references"),
    parameterSpec(model, "reference_images"),
  ];
  for (const candidate of candidates) {
    const maximum = Number(candidate?.max ?? candidate?.maximum);
    if (Number.isFinite(maximum) && maximum >= 0) return maximum;
  }
  if (String(media) === "video") {
    const frames = enumValues(
      model,
      "supported_frame_images",
      "supported_frame_types",
    );
    if (frames.length) return Math.max(1, frames.length);
  }
  return supportsReferences(model) ? Number.POSITIVE_INFINITY : 0;
}

function renderReferenceDraftInspector(
  assets,
  selectedModel,
  analysis,
  promptId,
) {
  const explicitCount = analysis.rows.filter(
    (row) => row.kind === "explicit",
  ).length;
  const guidedCount = analysis.rows.filter(
    (row) => row.kind === "guided",
  ).length;
  const limit = modelReferenceLimit(selectedModel);
  const overLimit = Number.isFinite(limit) && assets.length > limit;
  const incompatible = assets.length > 0 && !supportsReferences(selectedModel);
  const technique = state.techniques.find(
    (item) => item.id === state.activeTechnique,
  );
  const videoPlan =
    state.media === "video"
      ? videoReferencePlan(
          assets.map((asset) => referenceRole(asset, "video")),
          technique?.reference_mode,
        )
      : { error: "" };
  const error =
    analysis.error ||
    videoPlan.error ||
    (incompatible
      ? `${modelName(selectedModel)} does not advertise reference support.`
      : overLimit
        ? `${modelName(selectedModel)} advertises up to ${limit} references; ${assets.length} are attached.`
        : "");
  const summaryText = assets.length
    ? `${assets.length} attached · ${explicitCount} explicit${guidedCount ? ` · ${guidedCount} prompt-guided` : ""}${error ? " · action needed" : " · ready"}`
    : "No references · text-only generation";
  const details = dom(
    "details",
    {
      className: "orsw-ref-inspector",
      open: assets.length > 0,
      dataset: { referenceInspectorDraft: "" },
    },
    dom(
      "summary",
      {},
      dom(
        "span",
        {},
        dom("span", {
          className: "orsw-ref-inspector__title",
          text: "Reference Inspector",
        }),
        dom("span", {
          className: "orsw-ref-inspector__summary",
          text: summaryText,
        }),
      ),
    ),
  );
  const body = dom(
    "div",
    { className: "orsw-ref-inspector__body" },
    dom("p", {
      className: "orsw-ref-explainer",
      text:
        state.media === "image"
          ? "Click a shortcut to insert it. Shortcuts are compiled locally into ordinary numbered language; each selected image is still attached as visual context even when it is not named in the prompt."
          : "Video references use ordinary wording in the prompt. First/last-frame roles also choose the matching ComfyUI socket when the model exposes it.",
    }),
  );
  if (assets.length) {
    const list = dom("ol", {
      className: "orsw-ref-list",
      ariaLabel: "Ordered generation references",
    });
    assets.forEach((asset, index) => {
      const number = index + 1;
      const mention = analysis.rows[index] ?? {
        kind: "context",
        label: "Context only",
      };
      const roleId = `orsw-reference-role-${state.media}-${number}`;
      const roleSelect = dom("select", {
        className: "orsw-select",
        id: roleId,
        ariaLabel: `Role for Reference ${number}, ${assetName(asset)}`,
        onChange: (event) => setReferenceRole(asset, event.target.value),
      });
      for (const option of referenceRoleOptions(state.media)) {
        roleSelect.append(
          dom("option", {
            value: option.value,
            text: option.label,
            selected: option.value === referenceRole(asset),
          }),
        );
      }
      const rowError = incompatible || overLimit || Boolean(videoPlan.error);
      list.append(
        dom(
          "li",
          {
            className: "orsw-ref-row",
            dataset: { state: rowError ? "error" : "ready" },
          },
          dom(
            "figure",
            { className: "orsw-ref-row__thumb" },
            dom("img", {
              src: assetImageUrl(asset),
              alt: "",
              loading: "lazy",
            }),
            dom("figcaption", {
              className: "orsw-ref-row__number",
              text: number,
              ariaLabel: `Reference ${number}`,
            }),
          ),
          dom(
            "div",
            { className: "orsw-ref-row__identity" },
            dom("strong", { text: assetName(asset) }),
            button(
              state.media === "image"
                ? referenceToken(number)
                : `Reference ${number}`,
              "orsw-ref-token",
              () => insertReferenceMention(number),
              {
                ariaLabel: `Insert ${state.media === "image" ? referenceToken(number) : `Reference ${number}`} in the prompt`,
              },
            ),
            dom(
              "div",
              { className: "orsw-ref-row__meta" },
              dom("span", {
                className: "orsw-ref-state",
                dataset: { state: mention.kind },
                text: mention.label,
              }),
              dom("span", {
                className: "orsw-ref-state",
                dataset: { state: rowError ? "error" : "ready" },
                text: rowError ? "Cannot connect yet" : "Ready to connect",
              }),
            ),
          ),
          dom(
            "div",
            { className: "orsw-ref-row__role" },
            dom("label", { for: roleId, text: "Role / prompt guidance" }),
            roleSelect,
          ),
          dom(
            "div",
            { className: "orsw-ref-row__actions" },
            button("↑", "", () => moveSelectedReference(index, index - 1), {
              disabled: index === 0,
              ariaLabel: `Move Reference ${number} earlier`,
            }),
            button("↓", "", () => moveSelectedReference(index, index + 1), {
              disabled: index === assets.length - 1,
              ariaLabel: `Move Reference ${number} later`,
            }),
            button("↗", "", () => openSafeWindow(assetImageUrl(asset)), {
              ariaLabel: `Open Reference ${number}`,
            }),
            button(
              "×",
              "",
              () => {
                removeSelectedAsset(asset);
                renderMain();
                renderRail();
              },
              {
                ariaLabel: `Remove Reference ${number}, ${assetName(asset)}`,
              },
            ),
          ),
        ),
      );
    });
    body.append(list);
  }
  if (error)
    body.append(
      dom("p", {
        className: "orsw-ref-alert",
        id: "orsw-reference-prompt-error",
        role: "alert",
        text: error,
        onClick: () => document.getElementById(promptId)?.focus(),
      }),
    );
  if (assets.length > 1)
    body.append(
      dom("p", {
        className: "orsw-ref-caveat",
        text: "Exact duplicate images are encoded once, so aliases follow the unique encoded order. The completed job inspector reports attached versus encoded counts.",
      }),
    );
  details.append(body);
  return { element: details, error };
}

function renderCreatePage() {
  const activeTechnique = state.techniques.find(
    (item) => item.id === state.activeTechnique,
  );
  if (activeTechnique?.graph?.nodes?.length)
    return renderTechniqueComposer(activeTechnique);
  const page = dom("div", { className: "orsw-create" });
  const brief = dom(
    "section",
    { className: "orsw-create__brief" },
    pageHeading(
      "Easy Studio Mode",
      state.media === "image" ? "Make the frame." : "Direct the motion.",
      state.media === "image"
        ? "Describe the image, choose a reference if you have one, and create. Every catalogue-specific control stays available when you open the node in ComfyUI."
        : "Start with an idea or a frame. Studio chooses only compatible controls and leaves the full OpenRouter node editable on the canvas.",
      "orsw-title",
    ),
  );
  const recentDone = state.jobs.filter((job) => job?.has_output).slice(0, 3);
  if (recentDone.length) {
    const list = dom("div", { className: "orsw-result-feed" });
    list.append(
      dom("p", { className: "orsw-label", text: "Recently finished" }),
    );
    for (const job of recentDone) {
      const actions = dom("div", { className: "orsw-card-actions" });
      actions.append(button("View", "orsw-small", () => openArtifact(job)));
      if (jobHasReferences(job))
        actions.append(
          button("Compare refs", "orsw-small", (event) =>
            openReferenceInspector(job, event.currentTarget),
          ),
        );
      if (job.media_type === "image") {
        actions.append(
          button(
            "Open in Canvas",
            "orsw-small",
            () => void openJobOnCanvas(job),
          ),
        );
      }
      list.append(
        dom(
          "article",
          { className: "orsw-result-card" },
          jobPreview(job),
          dom(
            "div",
            {},
            dom("strong", { text: job.model_id ?? "OpenRouter output" }),
            dom("small", {
              text: `${job.media_type ?? "media"} · ${friendlyDate(job.updated_at)}`,
            }),
            actions,
          ),
        ),
      );
    }
    brief.append(list);
  }

  const compose = dom("section", {
    className: "orsw-compose",
    ariaLabel: "Generation controls",
  });
  const warning = warningBlock();
  if (warning) compose.append(warning);

  const promptId = `orsw-prompt-${state.media}`;
  const selectedAssets = selectedAssetsInOrder();
  const promptAnalysis = referencePromptAnalysis(
    state.prompt[state.media],
    selectedAssets.length,
    state.media,
  );
  const prompt = dom("textarea", {
    className: "orsw-textarea",
    id: promptId,
    value: state.prompt[state.media],
    placeholder:
      state.media === "image"
        ? state.selectedAssets.size > 1
          ? "Use @image_ref1 for the subject and @image_ref2 for the style…"
          : state.selectedAssets.size === 1
            ? "Keep the identity from @image_ref1 and place it in a snowy forest…"
            : "A quiet product portrait, morning light grazing brushed aluminum…"
        : "The character turns toward camera as rain begins, slow dolly in…",
    onInput: (event) => {
      state.prompt[state.media] = event.target.value;
    },
    onBlur: (event) => {
      syncReferenceRoleInstructions();
      // Do not replace the pressed/focused control between blur and click. Every
      // Studio control that changes state renders itself, while Create/Open also
      // recompute prompt preflight before they can queue anything.
      const next = event.relatedTarget;
      if (
        next instanceof Element &&
        next.closest(`#${WORKSPACE_ID}`) &&
        next.closest(
          'button, summary, select, input, textarea, a, [role="button"], [role="tab"]',
        )
      )
        return;
      renderMain();
    },
    ariaInvalid: promptAnalysis.error ? "true" : "false",
    ariaDescribedBy: promptAnalysis.error
      ? "orsw-reference-prompt-error"
      : undefined,
  });
  compose.append(
    dom(
      "div",
      { className: "orsw-field" },
      dom("label", { for: promptId, text: "Creative direction" }),
      prompt,
      dom("p", {
        className: "orsw-field-note",
        text:
          state.media === "image" && state.selectedAssets.size
            ? "Prompt required · @image_ref1 maps locally to Reference 1; OpenRouter receives ordinary numbered instructions."
            : "Prompt required for every generation request.",
      }),
    ),
  );

  const selected = selectedModelRecord();
  const selectedId = state.selectedModel[state.media];
  const modelButton = dom(
    "button",
    {
      type: "button",
      className: "orsw-model-button",
      onClick: () => {
        state.tab = "models";
        renderHeader();
        renderMain();
      },
    },
    dom("span", {
      className: "orsw-model-button__glyph",
      text: selectedId === "auto" ? "A" : state.media === "image" ? "I" : "V",
    }),
    dom(
      "span",
      {},
      dom("strong", {
        text: selectedId === "auto" ? "Auto — best fit" : modelName(selected),
      }),
      dom("small", {
        text:
          selectedId === "auto"
            ? selected
              ? `Currently ${modelName(selected)}`
              : "Choose from the live catalogue"
            : modelId(selected),
      }),
    ),
    dom("span", { text: "→", ariaHidden: "true" }),
  );
  compose.append(
    dom(
      "div",
      { className: "orsw-field" },
      dom("label", { text: "Model" }),
      modelButton,
    ),
  );

  const options = formatOptions(state.media);
  const formatGrid = dom("div", { className: "orsw-grid-fields" });
  formatGrid.append(
    selectControl(
      "Format",
      options.ratios,
      state.format[state.media].aspect_ratio,
      (value) => {
        state.format[state.media].aspect_ratio = value;
      },
      { id: `orsw-ratio-${state.media}` },
    ),
  );
  formatGrid.append(
    selectControl(
      "Resolution",
      options.resolutions,
      state.format[state.media].resolution,
      (value) => {
        state.format[state.media].resolution = value;
      },
      { id: `orsw-resolution-${state.media}` },
    ),
  );
  if (state.media === "video") {
    formatGrid.append(
      selectControl(
        "Duration",
        options.durations.map((value) => ({
          value,
          label: `${value} seconds`,
        })),
        state.format.video.duration,
        (value) => {
          state.format.video.duration = Number(value);
        },
        { id: "orsw-duration-video" },
      ),
    );
  } else {
    formatGrid.append(
      selectControl(
        "File",
        options.formats,
        state.format.image.output_format,
        (value) => {
          state.format.image.output_format = value;
        },
        { id: "orsw-output-image" },
      ),
    );
  }
  compose.append(dom("div", { className: "orsw-field" }, formatGrid));

  const refHead = dom(
    "div",
    { className: "orsw-ref-head" },
    dom(
      "div",
      {},
      dom("span", { className: "orsw-label", text: "References" }),
      dom("p", {
        text:
          selected && !supportsReferences(selected)
            ? "This model may ignore references. Choose another model or Auto."
            : state.media === "image"
              ? "Ordered left to right. Say first/second image, or use local @image_ref1 shortcuts."
              : "Ordered left to right. First/last-frame techniques use the first two selections.",
      }),
    ),
    uploadButton("Add image", async (files) => {
      for (const file of files) await uploadAsset(file, { select: true });
      renderMain();
      renderRail();
    }),
  );
  const refStrip = dom("div", { className: "orsw-ref-strip" });
  if (!selectedAssets.length)
    refStrip.append(
      dom("p", {
        className: "orsw-ref-empty",
        text: "No references selected — text-only creation is ready.",
      }),
    );
  for (const [index, asset] of selectedAssets.entries()) {
    const referenceNumber = index + 1;
    refStrip.append(
      dom(
        "div",
        { className: "orsw-ref" },
        dom("span", {
          className: "orsw-ref__index",
          text: referenceNumber,
          ariaHidden: "true",
        }),
        dom("img", {
          src: assetImageUrl(asset),
          alt: `Reference ${referenceNumber}: ${assetName(asset)}`,
          loading: "lazy",
        }),
        button(
          "×",
          "",
          () => {
            removeSelectedAsset(asset);
            renderMain();
            renderRail();
          },
          {
            ariaLabel: `Remove Reference ${referenceNumber}, ${assetName(asset)}`,
          },
        ),
      ),
    );
  }
  const draftInspector = renderReferenceDraftInspector(
    selectedAssets,
    selected,
    promptAnalysis,
    promptId,
  );
  compose.append(refHead, refStrip, draftInspector.element);

  const actions = dom(
    "div",
    { className: "orsw-actions" },
    button(
      state.creating ? "Adding to queue…" : `Create ${state.media}`,
      "orsw-primary",
      () => void createFromStudio(true),
      { disabled: state.creating || Boolean(draftInspector.error) },
    ),
    button(
      "Open in Canvas",
      "orsw-secondary",
      () => void createFromStudio(false),
    ),
  );
  compose.append(actions);
  compose.append(
    dom("p", {
      className: "orsw-status",
      dataset: { actionStatus: "", kind: state.actionKind },
      role: state.actionKind === "error" ? "alert" : "status",
      ariaLive: "polite",
      text: state.actionMessage,
    }),
  );
  compose.append(
    dom("p", {
      className: "orsw-cost-note",
      text: selected
        ? `${priceSummary(selected)}. Final price and supported advanced controls come from OpenRouter when the workflow runs.`
        : "Select a model to see its catalogue pricing. Creating uses your own OpenRouter account.",
    }),
  );
  page.append(brief, compose);
  return page;
}

function filteredModels() {
  const filters = state.explorer;
  const query = filters.query.trim().toLowerCase();
  let models = modelsForMedia().filter((model) => {
    const haystack =
      `${modelName(model)} ${modelId(model)} ${model?.description ?? ""}`.toLowerCase();
    if (query && !haystack.includes(query)) return false;
    if (filters.references && !supportsReferences(model)) return false;
    if (filters.audio && !supportsGeneratedAudio(model)) return false;
    if (filters.speed === "fast" && !isFastModel(model)) return false;
    if (filters.price === "priced" && !primaryPricingEntries(model).length)
      return false;
    if (filters.resolution === "2k" && maxResolution(model) < 2000)
      return false;
    if (filters.duration !== "any") {
      const durations = durationValues(model);
      if (
        filters.duration === "short" &&
        durations.length &&
        Math.min(...durations) > 5
      )
        return false;
      if (
        filters.duration === "long" &&
        (!durations.length || Math.max(...durations) <= 10)
      )
        return false;
    }
    return true;
  });
  const recentRank = new Map(state.recents.map((id, index) => [id, index]));
  models.sort((a, b) => {
    if (filters.sort === "name")
      return modelName(a).localeCompare(modelName(b));
    if (filters.sort === "speed")
      return (
        Number(isFastModel(b)) - Number(isFastModel(a)) ||
        modelName(a).localeCompare(modelName(b))
      );
    if (filters.sort === "recent")
      return (
        (recentRank.get(modelId(a)) ?? 999) -
        (recentRank.get(modelId(b)) ?? 999)
      );
    return (
      Number(state.favorites.has(modelId(b))) -
        Number(state.favorites.has(modelId(a))) ||
      Number(isFastModel(b)) - Number(isFastModel(a))
    );
  });
  return models;
}

function renderModelsPage() {
  const page = dom("section", { className: "orsw-page" });
  const heading = dom(
    "div",
    { className: "orsw-page-head" },
    pageHeading(
      "Visual Model Explorer",
      "Choose by capability, not jargon.",
      `Every ${state.media} model in your current OpenRouter catalogue, with useful signals surfaced before you build the node.`,
    ),
    mediaSwitch(),
  );
  page.append(heading);
  const warning = warningBlock();
  if (warning) page.append(warning);
  const tools = dom("div", { className: "orsw-explorer-tools" });
  const search = dom("input", {
    className: "orsw-input",
    type: "search",
    value: state.explorer.query,
    placeholder: "Search model, provider, capability…",
    ariaLabel: "Search models",
    onInput: (event) => {
      state.explorer.query = event.target.value;
      renderModelResults(page);
    },
  });
  tools.append(
    search,
    rawSelect(
      "Speed",
      [
        ["any", "Any speed"],
        ["fast", "Fast / Flash"],
      ],
      state.explorer.speed,
      (value) => {
        state.explorer.speed = value;
        renderMain();
      },
    ),
    rawSelect(
      "Price",
      [
        ["any", "Any price"],
        ["priced", "Pricing listed"],
      ],
      state.explorer.price,
      (value) => {
        state.explorer.price = value;
        renderMain();
      },
    ),
    rawSelect(
      "Resolution",
      [
        ["any", "Any resolution"],
        ["2k", "2K or higher"],
      ],
      state.explorer.resolution,
      (value) => {
        state.explorer.resolution = value;
        renderMain();
      },
    ),
    rawSelect(
      "Sort",
      [
        ["recommended", "Recommended"],
        ["recent", "Recently used"],
        ["speed", "Speed"],
        ["name", "Name"],
      ],
      state.explorer.sort,
      (value) => {
        state.explorer.sort = value;
        renderMain();
      },
    ),
  );
  page.append(tools);
  const flags = dom("div", { className: "orsw-filter-flags" });
  flags.append(
    button(
      "Reference input",
      "orsw-small",
      () => {
        state.explorer.references = !state.explorer.references;
        renderMain();
      },
      { ariaPressed: String(state.explorer.references) },
    ),
    button(
      "Native audio",
      "orsw-small",
      () => {
        state.explorer.audio = !state.explorer.audio;
        renderMain();
      },
      { ariaPressed: String(state.explorer.audio) },
    ),
  );
  if (state.media === "video") {
    flags.append(
      rawSelect(
        "Duration",
        [
          ["any", "Any duration"],
          ["short", "5 seconds or less"],
          ["long", "Longer than 10 seconds"],
        ],
        state.explorer.duration,
        (value) => {
          state.explorer.duration = value;
          renderMain();
        },
      ),
    );
  }
  flags.append(
    dom("span", {
      className: "orsw-result-count",
      dataset: { resultCount: "" },
    }),
  );
  page.append(flags, dom("div", { dataset: { modelResults: "" } }));
  renderModelResults(page);
  requestAnimationFrame(() => {
    const current = page.querySelector('input[type="search"]');
    if (current && document.activeElement?.type === "search") {
      current.focus();
      current.setSelectionRange(current.value.length, current.value.length);
    }
  });
  return page;
}

function rawSelect(label, choices, current, onChange) {
  const select = dom("select", {
    className: "orsw-select",
    ariaLabel: label,
    onChange: (event) => onChange(event.target.value),
  });
  for (const [value, text] of choices)
    select.append(dom("option", { value, text, selected: value === current }));
  return select;
}

function renderModelResults(root = document) {
  const host = root.querySelector?.("[data-model-results]");
  if (!host) return;
  const models = filteredModels();
  const count = root.querySelector?.("[data-result-count]");
  if (count) count.textContent = `${models.length} catalogue models`;
  const grid = dom("div", { className: "orsw-model-grid" });
  if (!state.explorer.query) grid.append(modelCard(null, 0, true));
  models.forEach((model, index) =>
    grid.append(modelCard(model, index + 1, false)),
  );
  if (!grid.childElementCount)
    grid.append(
      dom("div", {
        className: "orsw-empty",
        text: "No models match those filters. Clear one filter or switch media type.",
      }),
    );
  host.replaceChildren(grid);
}

function modelCard(model, index, automatic) {
  const id = automatic ? "auto" : modelId(model);
  const selected = state.selectedModel[state.media] === id;
  const card = dom("article", {
    className: `orsw-model-card${automatic ? " orsw-model-card--auto" : ""}`,
    dataset: { selected: String(selected) },
  });
  const top = dom(
    "div",
    { className: "orsw-model-card__top" },
    dom("span", {
      className: "orsw-model-card__index",
      text: automatic ? "AUTO" : String(index).padStart(2, "0"),
    }),
  );
  if (!automatic) {
    top.append(
      button(
        state.favorites.has(id) ? "★" : "☆",
        "orsw-favorite",
        (event) => {
          event.stopPropagation();
          if (state.favorites.has(id)) state.favorites.delete(id);
          else state.favorites.add(id);
          storeArray(FAVORITES_KEY, state.favorites);
          renderMain();
        },
        {
          ariaLabel: `${state.favorites.has(id) ? "Remove" : "Add"} ${modelName(model)} ${state.favorites.has(id) ? "from" : "to"} favorites`,
          ariaPressed: String(state.favorites.has(id)),
        },
      ),
    );
  }
  const autoChoice = automatic ? autoModel() : null;
  card.append(
    top,
    dom("h3", {
      text: automatic ? "Best fit for this brief" : modelName(model),
    }),
    dom("p", {
      className: "orsw-model-card__id",
      text: automatic
        ? autoChoice
          ? `Rule-based choice: ${modelId(autoChoice)}`
          : "Catalogue is not available yet"
        : id,
    }),
  );
  const badges = dom("div", { className: "orsw-badges" });
  const values = automatic
    ? ["smart defaults", "capability match", "editable"]
    : capabilityBadges(model);
  values.forEach((value) =>
    badges.append(dom("span", { className: "orsw-badge", text: value })),
  );
  if (!values.length)
    badges.append(dom("span", { className: "orsw-badge", text: state.media }));
  card.append(badges);
  card.append(
    dom(
      "div",
      { className: "orsw-model-card__foot" },
      dom("span", {
        className: "orsw-price",
        text: automatic ? "Resolves before queue" : priceSummary(model),
      }),
      button(
        selected ? "Selected" : "Use model",
        "orsw-small",
        () => {
          state.selectedModel[state.media] = id;
          if (!automatic) rememberModel(id);
          syncFormatToModel();
          state.tab = "create";
          renderHeader();
          renderMain();
        },
        { ariaPressed: String(selected) },
      ),
    ),
  );
  return card;
}

function renderTechniquesPage() {
  const page = dom("section", { className: "orsw-page" });
  page.append(
    dom(
      "div",
      { className: "orsw-page-head" },
      pageHeading(
        "One-click Techniques",
        "A strong first move, still yours to edit.",
        "Each recipe fills the brief and compatible format, then returns you to Studio Mode. Nothing generates until you press Create.",
      ),
      mediaSwitch(),
    ),
  );
  const techniques = state.techniques.filter(
    (item) => item.media === state.media || item.media === "mixed",
  );
  const grid = dom("div", { className: "orsw-tech-grid" });
  techniques.forEach((technique, index) => {
    grid.append(
      dom(
        "article",
        { className: "orsw-tech" },
        dom("div", {
          className: "orsw-tech__number",
          text: technique.number ?? String(index + 1).padStart(2, "0"),
        }),
        dom(
          "div",
          { className: "orsw-tech__body" },
          dom(
            "div",
            {},
            dom("h3", { text: technique.name }),
            dom("p", { text: technique.description }),
          ),
          dom(
            "div",
            { className: "orsw-tech__foot" },
            dom("span", {
              className: "orsw-tech__media",
              text: technique.media,
            }),
            button("Use technique →", "orsw-small", () =>
              applyTechnique(technique),
            ),
          ),
        ),
      ),
    );
  });
  if (!techniques.length)
    grid.append(
      dom("div", {
        className: "orsw-empty",
        text: "No techniques are available for this media type yet.",
      }),
    );
  page.append(grid);
  return page;
}

function renderTechniqueComposer(technique) {
  const page = dom("div", { className: "orsw-create" });
  const nodeCount = technique.graph?.nodes?.length ?? 0;
  const outputCount = technique.graph?.outputs?.length ?? 0;
  const brief = dom(
    "section",
    { className: "orsw-create__brief" },
    pageHeading(
      `${technique.badge} · ${technique.category}`,
      technique.title ?? technique.name,
      technique.description,
      "orsw-title",
    ),
    dom(
      "div",
      { className: "orsw-badges", style: { marginTop: "28px" } },
      dom("span", {
        className: "orsw-badge",
        text: `${nodeCount} editable node${nodeCount === 1 ? "" : "s"}`,
      }),
      dom("span", {
        className: "orsw-badge",
        text: `${outputCount} output${outputCount === 1 ? "" : "s"}`,
      }),
      dom("span", { className: "orsw-badge", text: "nothing runs yet" }),
    ),
    button(
      "← Single generation",
      "orsw-quiet",
      () => {
        state.activeTechnique = null;
        state.techniqueInputs = {};
        state.techniqueSettings = {};
        setActionMessage("", "status", false);
        renderMain();
      },
      { style: { marginTop: "22px" } },
    ),
  );
  const compose = dom("section", {
    className: "orsw-compose",
    ariaLabel: `${technique.title} recipe inputs`,
  });
  const warning = warningBlock();
  if (warning) compose.append(warning);
  for (const descriptor of technique.required_inputs ?? [])
    compose.append(renderTechniqueInput(descriptor, true));
  if ((technique.optional_inputs ?? []).length) {
    compose.append(
      dom("p", {
        className: "orsw-kicker",
        text: "Optional direction",
        style: { marginTop: "27px" },
      }),
    );
    for (const descriptor of technique.optional_inputs)
      compose.append(renderTechniqueInput(descriptor, false));
  }
  const settings = technique.defaults?.settings ?? {};
  if (Object.keys(settings).length) {
    const settingGrid = dom("div", {
      className: "orsw-grid-fields",
      style: { marginTop: "24px" },
    });
    for (const [key, defaultValue] of Object.entries(settings))
      settingGrid.append(
        renderTechniqueSetting(
          key,
          state.techniqueSettings[key] ?? defaultValue,
        ),
      );
    compose.append(
      dom("p", {
        className: "orsw-kicker",
        text: "Shared settings",
        style: { marginTop: "29px" },
      }),
      settingGrid,
    );
  }
  compose.append(
    dom(
      "div",
      { className: "orsw-actions" },
      button(
        state.creating
          ? "Building recipe…"
          : `Create ${nodeCount} node${nodeCount === 1 ? "" : "s"}`,
        "orsw-primary",
        () => void createTechniqueFromStudio(technique, true),
        { disabled: state.creating },
      ),
      button(
        "Open subgraph",
        "orsw-secondary",
        () => void createTechniqueFromStudio(technique, false),
      ),
    ),
    dom("p", {
      className: "orsw-status",
      dataset: { actionStatus: "", kind: state.actionKind },
      role: state.actionKind === "error" ? "alert" : "status",
      ariaLive: "polite",
      text: state.actionMessage,
    }),
    dom("p", {
      className: "orsw-cost-note",
      text: `This recipe creates ${nodeCount} independent generation node${nodeCount === 1 ? "" : "s"}. Create queues the whole editable subgraph through your own OpenRouter account; Open subgraph never queues.`,
    }),
  );
  page.append(brief, compose);
  return page;
}

function renderTechniqueInput(descriptor, required) {
  const id = `orsw-technique-${descriptor.id}`;
  const value = state.techniqueInputs[descriptor.id] ?? "";
  let control;
  if (descriptor.type === "select") {
    control = dom("select", {
      className: "orsw-select",
      id,
      required,
      onChange: (event) => {
        state.techniqueInputs[descriptor.id] = event.target.value;
      },
    });
    if (!required)
      control.append(
        dom("option", {
          value: "",
          text: "Use default / none",
          selected: !value,
        }),
      );
    for (const option of descriptor.options ?? [])
      control.append(
        dom("option", {
          value: option,
          text: option,
          selected: String(option) === String(value),
        }),
      );
  } else if (["image", "images"].includes(descriptor.type)) {
    control = dom("select", {
      className: "orsw-select",
      id,
      required,
      onChange: (event) => {
        state.techniqueInputs[descriptor.id] =
          descriptor.type === "images"
            ? event.target.value
              ? [event.target.value]
              : []
            : event.target.value;
      },
    });
    control.append(
      dom("option", {
        value: "",
        text: state.assets.length
          ? "Choose a local asset…"
          : "Upload an image to continue",
        selected: !value || (Array.isArray(value) && !value.length),
      }),
    );
    for (const asset of state.assets) {
      const selected = Array.isArray(value)
        ? value.includes(assetId(asset))
        : String(value) === assetId(asset);
      control.append(
        dom("option", {
          value: assetId(asset),
          text: assetName(asset),
          selected,
        }),
      );
    }
  } else if (descriptor.type === "number") {
    control = dom("input", {
      className: "orsw-input",
      id,
      type: "number",
      value,
      required,
      min: descriptor.min,
      max: descriptor.max,
      step: descriptor.step ?? 1,
      onInput: (event) => {
        state.techniqueInputs[descriptor.id] = Number(event.target.value);
      },
    });
  } else {
    const tag = descriptor.multiline ? "textarea" : "input";
    control = dom(tag, {
      className: descriptor.multiline ? "orsw-textarea" : "orsw-input",
      id,
      type: tag === "input" ? "text" : undefined,
      value,
      required,
      placeholder: descriptor.placeholder ?? "",
      onInput: (event) => {
        state.techniqueInputs[descriptor.id] = event.target.value;
      },
    });
  }
  const field = dom(
    "div",
    { className: "orsw-field" },
    dom("label", {
      for: id,
      text: `${descriptor.label}${required ? " *" : ""}`,
    }),
    control,
    dom("span", {
      style: { color: "var(--orsw-dim)", fontSize: "10px", lineHeight: "1.45" },
      text: descriptor.help ?? "",
    }),
  );
  if (["image", "images"].includes(descriptor.type)) {
    field.append(
      uploadButton("Upload to library", async (files) => {
        const created = await uploadAsset(files[0], { kind: "reference" });
        state.techniqueInputs[descriptor.id] =
          descriptor.type === "images" ? [assetId(created)] : assetId(created);
        renderMain();
        renderRail();
      }),
    );
  }
  return field;
}

function renderTechniqueSetting(key, value) {
  const label = key.replaceAll("_", " ");
  const id = `orsw-technique-setting-${key}`;
  let choices = null;
  if (key === "aspect_ratio")
    choices = ["1:1", "4:3", "3:4", "4:5", "16:9", "9:16"];
  else if (key === "quality") choices = ["high", "medium", "standard", "low"];
  else if (key === "resolution")
    choices = ["480p", "720p", "1080p", "1K", "2K", "4K"];
  else if (key === "duration") choices = [4, 5, 6, 8, 10, 12];
  else if (key === "generate_audio") choices = ["false", "true"];
  if (choices)
    return selectControl(
      label,
      choices,
      value,
      (next) => {
        state.techniqueSettings[key] =
          typeof value === "number" ? Number(next) : next;
      },
      { id },
    );
  const input = dom("input", {
    className: "orsw-input",
    id,
    type: typeof value === "number" ? "number" : "text",
    value,
    onInput: (event) => {
      state.techniqueSettings[key] =
        typeof value === "number"
          ? Number(event.target.value)
          : event.target.value;
    },
  });
  return dom(
    "div",
    { className: "orsw-format" },
    dom("label", { className: "orsw-label", for: id, text: label }),
    input,
  );
}

function applyTechnique(technique) {
  state.media = technique.media === "mixed" ? "image" : technique.media;
  state.activeTechnique = technique.id;
  state.techniqueInputs = { ...(technique.defaults?.inputs ?? {}) };
  state.techniqueSettings = { ...(technique.defaults?.settings ?? {}) };
  const selectedIds = [...state.selectedAssets];
  let selectedIndex = 0;
  for (const descriptor of [
    ...(technique.required_inputs ?? []),
    ...(technique.optional_inputs ?? []),
  ]) {
    if (
      ["image", "images"].includes(descriptor.type) &&
      selectedIds[selectedIndex]
    ) {
      state.techniqueInputs[descriptor.id] =
        descriptor.type === "images"
          ? [selectedIds[selectedIndex]]
          : selectedIds[selectedIndex];
      selectedIndex += 1;
    }
  }
  if (technique.prompt) state.prompt[state.media] = technique.prompt;
  const format = state.format[technique.media];
  if (technique.aspect_ratio)
    format.aspect_ratio = String(technique.aspect_ratio);
  if (technique.resolution) format.resolution = String(technique.resolution);
  if (technique.duration) format.duration = Number(technique.duration);
  if (technique.model && byId(technique.media, String(technique.model)))
    state.selectedModel[technique.media] = String(technique.model);
  state.tab = "create";
  setActionMessage(
    `${technique.name} loaded. Adjust the brief or create when ready.`,
    "success",
    false,
  );
  renderHeader();
  renderMain();
}

function renderLibraryPage() {
  const page = dom("section", { className: "orsw-page" });
  page.append(
    dom(
      "div",
      { className: "orsw-page-head" },
      pageHeading(
        "Job & Asset Center",
        "Every take stays within reach.",
        "Inspect recent jobs, reopen outputs, turn a result into a reusable asset, or drag an asset back to the ComfyUI canvas.",
      ),
      button("Refresh", "orsw-secondary", async () => {
        await loadWorkspaceData({ quiet: true });
        renderMain();
        renderRail();
      }),
    ),
  );
  const warning = warningBlock();
  if (warning) page.append(warning);
  page.append(
    dom(
      "div",
      { className: "orsw-library-head" },
      segmentedControl(
        [
          ["jobs", "Jobs"],
          ["assets", "Assets"],
        ],
        state.library,
        (value) => {
          state.library = value;
          renderMain();
        },
      ),
      state.library === "assets"
        ? uploadButton("Upload image", async (files) => {
            for (const file of files) await uploadAsset(file);
            renderMain();
            renderRail();
          })
        : dom("span", {
            className: "orsw-result-count",
            text: `${state.jobs.length} recent jobs`,
          }),
    ),
  );
  page.append(
    state.library === "jobs"
      ? renderJobList(state.jobs, false)
      : renderAssetGrid(state.assets, false),
  );
  return page;
}

function jobReferenceSummary(job) {
  const summary = job?.reference_summary;
  return summary && typeof summary === "object" ? summary : null;
}

function jobHasReferences(job) {
  const summary = jobReferenceSummary(job);
  return Boolean(
    summary?.available &&
      Math.max(
        Number(summary?.attached_count ?? 0) || 0,
        Number(summary?.encoded_count ?? 0) || 0,
        Number(summary?.total ?? 0) || 0,
      ) > 0,
  );
}

function closeReferenceInspector() {
  const inspector = state.referenceInspector;
  document.querySelector(`#${WORKSPACE_ID} .orsw-ref-modal`)?.remove();
  const shell = document.querySelector(`#${WORKSPACE_ID} .orsw-shell`);
  shell?.querySelector(".orsw-header")?.removeAttribute("inert");
  shell?.querySelector(".orsw-body")?.removeAttribute("inert");
  state.referenceInspector = null;
  inspector?.returnFocus?.focus?.();
}

function openReferenceInspector(job, trigger = document.activeElement) {
  state.referenceInspector = {
    jobId: String(job?.local_job_id ?? ""),
    jobSnapshot: job,
    selectedIndex: 0,
    returnFocus: trigger,
  };
  renderReferenceInspectorDialog();
}

function referenceItems(job) {
  const summary = jobReferenceSummary(job) ?? {};
  const supplied = Array.isArray(summary.items) ? summary.items : [];
  const count = Math.max(
    supplied.length,
    Number(summary.encoded_count ?? summary.total ?? 0) || 0,
    Number(summary.attached_count ?? 0) || 0,
  );
  return Array.from({ length: count }, (_, index) => ({
    ordinal: index + 1,
    ...(supplied[index] ?? {}),
  }));
}

function renderReferenceInspectorDialog() {
  const inspector = state.referenceInspector;
  const shell = document.querySelector(`#${WORKSPACE_ID} .orsw-shell`);
  if (!inspector || !shell) return;
  shell.querySelector(".orsw-ref-modal")?.remove();
  const job =
    state.jobs.find(
      (item) => String(item?.local_job_id ?? "") === inspector.jobId,
    ) ?? inspector.jobSnapshot;
  if (!job) {
    closeReferenceInspector();
    return;
  }
  inspector.jobSnapshot = job;
  const summary = jobReferenceSummary(job) ?? {};
  const items = referenceItems(job);
  inspector.selectedIndex = Math.max(
    0,
    Math.min(inspector.selectedIndex, Math.max(0, items.length - 1)),
  );
  const selectedItem = items[inspector.selectedIndex] ?? null;
  const selectedAsset = selectedItem?.asset_id
    ? state.assets.find(
        (asset) => assetId(asset) === String(selectedItem.asset_id),
      )
    : null;
  const attachedCount = Number(summary.attached_count ?? 0) || 0;
  const encodedCount = Number(summary.encoded_count ?? summary.total ?? 0) || 0;
  const dispatch = referenceDispatchPresentation(job.status, summary);
  const modal = dom("div", {
    className: "orsw-ref-modal",
    role: "presentation",
    onMouseDown: (event) => {
      if (event.target === modal) closeReferenceInspector();
    },
  });
  const tabs = dom("div", {
    className: "orsw-ref-tabs",
    role: "group",
    ariaLabel: "Choose the before reference",
  });
  items.forEach((item, index) => {
    tabs.append(
      button(
        `Reference ${item.ordinal ?? index + 1}`,
        "",
        () => {
          state.referenceInspector.selectedIndex = index;
          renderReferenceInspectorDialog();
        },
        { ariaPressed: String(index === inspector.selectedIndex) },
      ),
    );
  });
  const beforeStage = dom("div", { className: "orsw-ref-pane__stage" });
  if (selectedAsset)
    beforeStage.append(
      dom("img", {
        src: assetImageUrl(selectedAsset),
        alt: `Before: Reference ${selectedItem?.ordinal ?? inspector.selectedIndex + 1}, ${assetName(selectedAsset)}`,
      }),
    );
  else
    beforeStage.append(
      dom("p", {
        className: "orsw-ref-missing",
        text: selectedItem
          ? "The encoded reference is recorded, but its original local thumbnail is unavailable. Older jobs and deleted assets can still retain safe transmission evidence."
          : "No encoded references are recorded for this job.",
      }),
    );
  const afterStage = dom("div", { className: "orsw-ref-pane__stage" });
  if (job?.has_output) {
    if (job?.media_type === "video")
      afterStage.append(
        dom("video", {
          src: jobArtifactUrl(job),
          controls: true,
          playsInline: true,
          preload: "metadata",
          ariaLabel: "After: generated video result",
        }),
      );
    else
      afterStage.append(
        dom("img", {
          src: jobArtifactUrl(job),
          alt: "After: generated image result",
        }),
      );
  } else
    afterStage.append(
      dom("p", {
        className: "orsw-ref-missing",
        text: `The result is not available yet. Current job status: ${job?.status ?? "unknown"}.`,
      }),
    );
  const body = dom(
    "div",
    { className: "orsw-ref-dialog__body" },
    items.length ? tabs : null,
    dom(
      "div",
      {
        className: "orsw-ref-evidence",
        style: { marginTop: items.length ? "12px" : "0" },
      },
      dom(
        "section",
        { className: "orsw-ref-pane", ariaLabel: "Before reference" },
        dom(
          "div",
          { className: "orsw-ref-pane__label" },
          dom("span", {
            text: `Before · Reference ${selectedItem?.ordinal ?? 1}`,
          }),
          dom("span", {
            text: String(selectedItem?.role ?? "visual context").replaceAll(
              "_",
              " ",
            ),
          }),
        ),
        beforeStage,
      ),
      dom(
        "section",
        { className: "orsw-ref-pane", ariaLabel: "Generated result" },
        dom(
          "div",
          { className: "orsw-ref-pane__label" },
          dom("span", { text: "After · Generated result" }),
          dom("span", { text: String(job?.status ?? "unknown") }),
        ),
        afterStage,
      ),
    ),
    dom(
      "div",
      {
        className: "orsw-ref-journey",
        ariaLabel: "Reference request evidence",
      },
      dom(
        "section",
        {
          className: "orsw-ref-step",
          dataset: { state: attachedCount || encodedCount ? "done" : "idle" },
        },
        dom("strong", { text: "1 · Attached in Studio" }),
        dom("small", {
          text: attachedCount
            ? `${attachedCount} local asset${attachedCount === 1 ? "" : "s"} linked to this job.`
            : encodedCount
              ? "Local asset links were not recorded for this older or canvas-created job."
              : "No local reference manifest was recorded.",
        }),
      ),
      dom(
        "section",
        {
          className: "orsw-ref-step",
          dataset: { state: encodedCount ? "done" : "idle" },
        },
        dom("strong", { text: "2 · Encoded in request" }),
        dom("small", {
          text: encodedCount
            ? `${encodedCount} unique reference${encodedCount === 1 ? " was" : "s were"} recorded in the redacted request payload.`
            : "No encoded reference entry was found in the local request summary.",
        }),
      ),
      dom(
        "section",
        { className: "orsw-ref-step", dataset: { state: dispatch.state } },
        dom("strong", { text: `3 · ${dispatch.label}` }),
        dom("small", { text: dispatch.detail }),
      ),
    ),
  );
  const closeButton = button("×", "orsw-close", closeReferenceInspector, {
    ariaLabel: "Close Reference Inspector",
  });
  const footerActions = dom("div", {
    className: "orsw-ref-dialog__actions",
  });
  if (job?.has_output) {
    footerActions.append(
      button("Open result", "orsw-secondary", () => openArtifact(job)),
    );
    if (job?.media_type === "image")
      footerActions.append(
        button(
          "Open in Canvas",
          "orsw-primary",
          () => void openJobOnCanvas(job),
        ),
      );
  }
  footerActions.append(
    button("Close", "orsw-secondary", closeReferenceInspector),
  );
  const dialog = dom(
    "section",
    {
      className: "orsw-ref-dialog",
      role: "dialog",
      ariaModal: "true",
      ariaLabelledby: "orsw-reference-inspector-title",
    },
    dom(
      "header",
      { className: "orsw-ref-dialog__head" },
      dom(
        "div",
        {},
        dom("h2", {
          id: "orsw-reference-inspector-title",
          text: "Reference Inspector",
        }),
        dom("p", {
          text: `${job?.model_id ?? "OpenRouter model"} · ${attachedCount} attached / ${encodedCount} encoded`,
        }),
      ),
      closeButton,
    ),
    body,
    dom(
      "footer",
      { className: "orsw-ref-dialog__foot" },
      dom("p", {
        text: "Evidence shows what Studio prepared and whether OpenRouter responded; it cannot prove how strongly a model used each reference.",
      }),
      footerActions,
    ),
  );
  modal.append(dialog);
  shell.querySelector(".orsw-header")?.setAttribute("inert", "");
  shell.querySelector(".orsw-body")?.setAttribute("inert", "");
  shell.append(modal);
  requestAnimationFrame(() => closeButton.focus());
}

function jobState(status) {
  const value = String(status ?? "").toLowerCase();
  if (["completed", "completed_decode_failed"].includes(value)) return "done";
  if (["failed", "cancelled", "expired"].includes(value)) return "error";
  if (value === "submission_unknown") return "warning";
  if (
    [
      "queued",
      "submitting",
      "submitted",
      "processing",
      "running",
      "polling",
    ].includes(value)
  )
    return "active";
  return "idle";
}

function friendlyDate(value) {
  if (!value) return "time unavailable";
  const date = new Date(value);
  return Number.isNaN(date.valueOf())
    ? String(value)
    : new Intl.DateTimeFormat(undefined, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }).format(date);
}

function money(value) {
  const number = Number(value);
  return Number.isFinite(number) && number >= 0
    ? `$${number
        .toFixed(number < 0.1 ? 4 : 2)
        .replace(/0+$/, "")
        .replace(/\.$/, "")}`
    : "—";
}

function jobPreview(job) {
  if (!job?.has_output) {
    return dom("span", {
      className: "orsw-job__dot",
      dataset: { state: jobState(job?.status) },
      title: String(job?.status ?? "unknown"),
    });
  }
  const label = `${job?.model_id ?? "OpenRouter"} ${job?.media_type ?? "media"} result`;
  if (job?.media_type === "video") {
    return dom("video", {
      className: "orsw-job__preview",
      src: jobArtifactUrl(job),
      muted: true,
      playsInline: true,
      preload: "metadata",
      ariaLabel: label,
    });
  }
  return dom("img", {
    className: "orsw-job__preview",
    src: jobArtifactUrl(job),
    alt: label,
    loading: "lazy",
  });
}

function renderJobList(jobs, compact) {
  const list = dom("div", { className: "orsw-job-list" });
  if (!jobs.length)
    return dom("div", {
      className: "orsw-empty",
      text: "No generations are in the local ledger yet. Your first Create will appear here.",
    });
  for (const job of jobs) {
    const status = String(job?.status ?? "unknown");
    const actions = dom("div", { className: "orsw-card-actions" });
    if (job?.has_output) {
      actions.append(button("Open", "orsw-small", () => openArtifact(job)));
      if (job?.media_type === "image") {
        actions.append(
          button("Canvas", "orsw-small", () => void openJobOnCanvas(job)),
        );
        if (!compact)
          actions.append(
            button("Save asset", "orsw-small", () => void saveJobAsAsset(job)),
          );
      }
    }
    if (jobHasReferences(job))
      actions.append(
        button("Inspect refs", "orsw-small", (event) =>
          openReferenceInspector(job, event.currentTarget),
        ),
      );
    if (
      job?.media_type === "video" &&
      !["completed", "failed", "cancelled", "expired"].includes(
        status.toLowerCase(),
      )
    )
      actions.append(
        button(
          "Resume in canvas",
          "orsw-small",
          () => void openResumeNode(job),
        ),
      );
    const detail = dom(
      "span",
      {},
      dom("strong", {
        text: job?.model_id ?? `${job?.media_type ?? "Media"} generation`,
      }),
      dom("small", {
        text: `${status} · ${friendlyDate(job?.updated_at)}${job?.error ? ` · ${job.error}` : ""}`,
      }),
      actions.childElementCount ? actions : null,
    );
    list.append(
      dom(
        "article",
        { className: "orsw-job" },
        jobPreview(job),
        detail,
        dom("span", {
          className: "orsw-job__cost",
          text: money(job?.actual_cost ?? job?.estimated_cost),
        }),
      ),
    );
  }
  return list;
}

function renderAssetGrid(assets, compact) {
  const grid = dom("div", { className: "orsw-asset-grid" });
  if (!assets.length)
    return dom("div", {
      className: "orsw-empty",
      text: "No reusable assets yet. Upload an image, or save a completed image job as an asset.",
    });
  for (const asset of assets) {
    const id = assetId(asset);
    const selected = state.selectedAssets.has(id);
    const referenceIndex = [...state.selectedAssets].indexOf(id);
    const preview = dom(
      "div",
      {
        className: "orsw-asset-card__preview",
        role: compact ? "button" : undefined,
        tabIndex: compact ? 0 : undefined,
        ariaLabel: compact
          ? `${selected ? "Remove" : "Use"} ${assetName(asset)} as a reference`
          : undefined,
      },
      dom("img", {
        src: assetImageUrl(asset),
        alt: assetName(asset),
        loading: "lazy",
      }),
      compact
        ? null
        : dom("span", {
            className: "orsw-asset-card__drag",
            text: "DRAG TO CANVAS",
          }),
    );
    if (compact) {
      preview.addEventListener("click", () => toggleAsset(asset));
      preview.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          toggleAsset(asset);
        }
      });
    }
    const actions = dom(
      "div",
      { className: "orsw-card-actions" },
      button(
        selected ? `Reference ${referenceIndex + 1}` : "Use reference",
        "orsw-small",
        () => toggleAsset(asset),
        { ariaPressed: String(selected) },
      ),
      button("Canvas", "orsw-small", () => void openAssetOnCanvas(asset)),
      button("Edit", "orsw-small", () => void openEditor(asset)),
      compact
        ? null
        : button("Open", "orsw-small", () =>
            openSafeWindow(assetImageUrl(asset)),
          ),
    );
    const card = dom(
      "article",
      {
        className: "orsw-asset-card",
        draggable: true,
        dataset: { selected: String(selected), assetId: id },
      },
      preview,
      dom(
        "div",
        { className: "orsw-asset-card__body" },
        dom("h3", { text: assetName(asset) }),
        dom("p", {
          text: `${asset?.kind ?? asset?.media_type ?? "image"} · ${friendlyDate(asset?.created_at)}`,
        }),
        actions,
      ),
    );
    card.addEventListener("dragstart", (event) => {
      event.dataTransfer.effectAllowed = "copy";
      event.dataTransfer.setData(ASSET_DRAG_TYPE, id);
      event.dataTransfer.setData("text/plain", `OpenRouter Studio asset ${id}`);
    });
    grid.append(card);
  }
  return grid;
}

function toggleAsset(asset) {
  const id = assetId(asset);
  if (state.selectedAssets.has(id)) removeSelectedAsset(asset);
  else {
    state.selectedAssets.add(id);
    syncReferenceRoleInstructions();
  }
  renderMain();
  renderRail();
}

function uploadButton(label, onFiles) {
  const input = dom("input", {
    type: "file",
    accept: "image/*",
    multiple: true,
    ariaLabel: label,
    onChange: async (event) => {
      const files = [...(event.target.files ?? [])];
      event.target.value = "";
      if (!files.length) return;
      try {
        await onFiles(files);
      } catch (error) {
        toast(
          error?.message ||
            "The image could not be added to the asset library.",
          "error",
        );
      }
    },
  });
  const control = dom(
    "label",
    { className: "orsw-small orsw-upload", tabIndex: 0 },
    label,
    input,
  );
  control.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      input.click();
    }
  });
  return control;
}

async function uploadAsset(
  file,
  {
    select = false,
    mask = null,
    name = null,
    sourceJobId = null,
    metadata = {},
    kind = null,
  } = {},
) {
  if (!(file instanceof Blob)) throw new Error("Choose a valid image file.");
  const form = new FormData();
  form.append("image", file, file.name || "studio-image.png");
  if (mask instanceof Blob) form.append("mask", mask, "studio-mask.png");
  form.append("name", name || file.name || "Studio asset");
  form.append("kind", kind || (mask ? "edit" : "image"));
  if (sourceJobId) form.append("source_job_id", String(sourceJobId));
  form.append("metadata", JSON.stringify(metadata));
  const payload = await readJson(
    await apiRequest("/assets", {
      method: "POST",
      headers: { "X-OpenRouter-Studio-Asset": "1" },
      body: form,
      cache: "no-store",
    }),
  );
  const created = payload.asset ?? payload;
  await loadAssets();
  if (select && assetId(created)) {
    state.selectedAssets.add(assetId(created));
    syncReferenceRoleInstructions();
  }
  toast(`${assetName(created)} saved to the local asset library.`, "success");
  return created;
}

function openSafeWindow(url) {
  const opened = window.open(url, "_blank", "noopener,noreferrer");
  if (opened) opened.opener = null;
}

function openArtifact(job) {
  if (!job?.has_output) {
    toast(
      "This job does not have a local artifact yet. Refresh after it completes.",
      "error",
    );
    return;
  }
  openSafeWindow(jobArtifactUrl(job));
}

async function saveJobAsAsset(job) {
  const existing = state.assets.find(
    (asset) =>
      String(asset?.source_job_id ?? "") === String(job?.local_job_id ?? ""),
  );
  if (existing) return existing;
  try {
    const payload = await readJson(
      await apiRequest("/assets", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-OpenRouter-Studio-Asset": "1",
        },
        body: JSON.stringify({
          source_job_id: String(job.local_job_id),
          name: job.output_name || `${job.model_id || "OpenRouter"} output`,
          kind: "image",
          metadata: { model_id: job.model_id },
        }),
        cache: "no-store",
      }),
    );
    const created = payload.asset ?? payload;
    toast(`${assetName(created)} saved to the local asset library.`, "success");
    await loadAssets();
    renderMain();
    renderRail();
    return created;
  } catch (error) {
    toast(error?.message || "Could not save this job as an asset.", "error");
    return null;
  }
}

async function openJobOnCanvas(job) {
  if (job?.media_type !== "image" || !job?.has_output) {
    toast(
      "Only completed image jobs can be opened as editable Studio assets.",
      "error",
    );
    return;
  }
  const asset = await saveJobAsAsset(job);
  if (asset) await openAssetOnCanvas(asset);
}

function normalizeSlotName(value) {
  return String(value ?? "")
    .split(".")
    .at(-1)
    .replace(/\[\d+\]$/, "")
    .toLowerCase();
}

function resolveNodeType(candidates) {
  const liteGraph = globalThis.LiteGraph;
  const registry = liteGraph?.registered_node_types ?? {};
  for (const candidate of candidates) {
    if (registry[candidate]) return candidate;
  }
  for (const [key, constructor] of Object.entries(registry)) {
    const names = [
      key,
      constructor?.comfyClass,
      constructor?.nodeData?.name,
      constructor?.title,
    ].map((value) => String(value ?? ""));
    if (
      candidates.some((candidate) =>
        names.some(
          (name) => name === candidate || name.endsWith(`/${candidate}`),
        ),
      )
    )
      return key;
  }
  return candidates[0];
}

function canvasPosition(clientPoint = null) {
  const canvas = app?.canvas;
  if (clientPoint && typeof canvas?.convertEventToCanvasOffset === "function") {
    try {
      return canvas.convertEventToCanvasOffset({
        clientX: clientPoint[0],
        clientY: clientPoint[1],
      });
    } catch {
      // Fall through to viewport math used by older LiteGraph releases.
    }
  }
  const display = canvas?.canvas;
  const scale = Number(canvas?.ds?.scale ?? 1) || 1;
  const offset = canvas?.ds?.offset ?? [0, 0];
  const x = clientPoint?.[0] ?? Number(display?.width ?? window.innerWidth) / 2;
  const y =
    clientPoint?.[1] ?? Number(display?.height ?? window.innerHeight) / 2;
  return [
    x / scale - Number(offset[0] ?? 0),
    y / scale - Number(offset[1] ?? 0),
  ];
}

function createGraphNode(candidates, position = null) {
  const graph = app?.canvas?.graph ?? app?.graph ?? app?.rootGraph;
  if (!graph?.add)
    throw new Error(
      "The ComfyUI graph is not ready. Wait for the canvas to load, then try again.",
    );
  const liteGraph = globalThis.LiteGraph;
  if (typeof liteGraph?.createNode !== "function")
    throw new Error(
      "This ComfyUI build does not expose node creation to extensions. Use Add Node and search for OpenRouter Studio instead.",
    );
  const type = resolveNodeType(candidates);
  const node = liteGraph.createNode(type);
  if (!node)
    throw new Error(
      `The ${candidates[0]} node is not registered. Restart ComfyUI after installing or updating OpenRouter Studio.`,
    );
  graph.add(node);
  node.pos = position ?? canvasPosition();
  node.setDirtyCanvas?.(true, true);
  return node;
}

function waitForPaint() {
  return new Promise((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(resolve)),
  );
}

function findWidget(node, names) {
  const widgets = node?.widgets ?? [];
  const exactNames = names.map((name) => String(name).toLowerCase());
  const exact = widgets.find((widget) =>
    exactNames.includes(String(widget?.name ?? "").toLowerCase()),
  );
  if (exact) return exact;
  const suffix = widgets.find((widget) => {
    const widgetName = String(widget?.name ?? "").toLowerCase();
    return exactNames.some((name) => widgetName.endsWith(`.${name}`));
  });
  if (suffix) return suffix;
  const normalized = names.map(normalizeSlotName);
  return widgets.find((widget) =>
    normalized.includes(normalizeSlotName(widget?.name)),
  );
}

async function setWidget(node, names, value, { required = false } = {}) {
  let widget = findWidget(node, names);
  for (let attempt = 0; !widget && attempt < 4; attempt += 1) {
    await waitForPaint();
    widget = findWidget(node, names);
  }
  if (!widget) {
    if (required)
      throw new Error(
        `The node does not expose its ${names[0]} control. The installed frontend and backend may be different versions.`,
      );
    return false;
  }
  let choices = widget?.options?.values;
  if (typeof choices === "function") {
    try {
      choices = choices();
    } catch {
      choices = [];
    }
  }
  const assignment = normalizeWidgetAssignment(value, widget.value, choices);
  if (!assignment.supported) {
    if (required) {
      throw new Error(
        `${node?.title ?? "This node"} does not support ${names[0]} = ${value}.`,
      );
    }
    return false;
  }
  const previous = widget.value;
  const nextValue = assignment.value;
  widget.value = nextValue;
  try {
    const callbackResult = widget.callback?.(
      nextValue,
      app?.canvas,
      node,
      [0, 0],
      null,
    );
    if (callbackResult && typeof callbackResult.then === "function")
      await callbackResult;
  } catch {
    // Some widget callbacks accept no context; onWidgetChanged below still updates serialization.
  }
  try {
    node.onWidgetChanged?.(widget.name, nextValue, previous, widget);
  } catch {
    // LiteGraph versions disagree on the callback signature; the direct value remains authoritative.
  }
  node.setDirtyCanvas?.(true, true);
  return true;
}

async function queueStudioNodes(targetNodes) {
  if (
    typeof app?.graphToPrompt !== "function" ||
    typeof app?.queuePrompt !== "function"
  ) {
    throw new Error(
      "This ComfyUI version cannot safely queue only the Studio nodes. Update ComfyUI, or use Open in Canvas and queue the selected nodes manually.",
    );
  }
  let scopedQueueSupported = false;
  try {
    scopedQueueSupported = Function.prototype.toString
      .call(app.queuePrompt)
      .includes("queueNodeIds");
  } catch {
    scopedQueueSupported = false;
  }
  if (!scopedQueueSupported) {
    throw new Error(
      "This ComfyUI build cannot safely isolate Studio from other output branches. Update ComfyUI, or choose Open in Canvas and queue the new output node manually.",
    );
  }
  const targetIds = targetNodes
    .map((node) => String(node?.id ?? ""))
    .filter(Boolean);
  if (!targetIds.length)
    throw new Error("Studio could not find an output node to queue.");

  const prompt = await app.graphToPrompt();
  const output = collectPromptClosure(prompt?.output, targetIds);
  const missing = targetIds.filter((id) => !Object.hasOwn(output, id));
  if (missing.length) {
    throw new Error(
      "Studio's output node is not executable yet. The subgraph remains on the canvas and nothing was queued.",
    );
  }
  if (app.processingQueue) {
    throw new Error(
      "ComfyUI is preparing another queue request. Wait a moment, then press Create again; no Studio generation was added.",
    );
  }
  const accepted = await app.queuePrompt(0, 1, { queueNodeIds: targetIds });
  if (accepted === false) {
    throw new Error(
      "ComfyUI rejected one or more Studio nodes. They remain editable on the canvas; open the Errors panel for details.",
    );
  }
  return accepted;
}

function inputIndex(node, names) {
  const inputs = node?.inputs ?? [];
  const requested = names.map((name) => String(name).toLowerCase());
  const matches = [];
  inputs.forEach((input, index) => {
    const full = String(input?.name ?? "").toLowerCase();
    const tail = normalizeSlotName(full);
    const named = requested.some((name) => {
      if (
        full === name ||
        full.endsWith(`.${name}`) ||
        full.includes(`.${name}.`)
      )
        return true;
      if (tail === name) return true;
      if (
        name === "reference_images" ||
        name === "reference_image" ||
        name === "input_references"
      ) {
        return (
          /^(reference|reference_image)_?\d+$/.test(tail) ||
          /\.reference_images\.reference_?\d+$/.test(full)
        );
      }
      return false;
    });
    if (named) matches.push(index);
  });
  return matches.find((index) => inputs[index]?.link == null) ?? -1;
}

function outputIndex(node, preferredType = "IMAGE") {
  const outputs = node?.outputs ?? [];
  const exact = outputs.findIndex(
    (output) => String(output?.type ?? "").toUpperCase() === preferredType,
  );
  if (exact >= 0) return exact;
  const named = outputs.findIndex((output) =>
    normalizeSlotName(output?.name).includes(preferredType.toLowerCase()),
  );
  return named >= 0 ? named : outputs.length ? 0 : -1;
}

function namedOutputIndex(node, names, preferredType) {
  const outputs = node?.outputs ?? [];
  const requested = names.map((name) => String(name).toLowerCase());
  const named = outputs.findIndex((output) => {
    const full = String(output?.name ?? "").toLowerCase();
    const tail = normalizeSlotName(full);
    return requested.some(
      (name) => full === name || full.endsWith(`.${name}`) || tail === name,
    );
  });
  return named >= 0 ? named : outputIndex(node, preferredType);
}

async function attachExecutionSink(
  generationNode,
  media,
  label = "OpenRouter Studio",
  outputNames = null,
  verticalOffset = 0,
) {
  const position = [
    Number(generationNode.pos?.[0] ?? 0) +
      Number(generationNode.size?.[0] ?? 360) +
      110,
    Number(generationNode.pos?.[1] ?? 0) + verticalOffset,
  ];
  const sink = createGraphNode(
    [media === "video" ? "SaveVideo" : "PreviewImage"],
    position,
  );
  sink.title = media === "video" ? `Save · ${label}` : `Preview · ${label}`;
  await waitForPaint();
  const source = namedOutputIndex(
    generationNode,
    outputNames ?? (media === "video" ? ["video"] : ["images", "image"]),
    media === "video" ? "VIDEO" : "IMAGE",
  );
  const target = inputIndex(
    sink,
    media === "video" ? ["video"] : ["images", "image"],
  );
  if (
    source < 0 ||
    target < 0 ||
    typeof generationNode.connect !== "function"
  ) {
    throw new Error(
      `ComfyUI added ${sink.title}, but its ${media} socket could not be connected. The graph was not queued.`,
    );
  }
  generationNode.connect(source, sink, target);
  if (media === "video")
    await setWidget(sink, ["filename_prefix"], "OpenRouterStudio/video");
  return sink;
}

async function createAssetNode(asset, position = null) {
  const node = createGraphNode(
    [
      "OpenRouterStudioAsset",
      "OpenRouterStudioLoadAsset",
      "OpenRouterStudioAssetInput",
    ],
    position,
  );
  await setWidget(node, ["asset_id", "asset", "id"], assetId(asset), {
    required: true,
  });
  node.title = assetName(asset);
  return node;
}

async function connectAssetReferences(generationNode, media, technique) {
  const assets = selectedAssetsInOrder();
  if (!assets.length) return { connected: 0, warnings: [], rows: [] };
  const warnings = [];
  const rows = [];
  let connected = 0;
  const base = generationNode.pos ?? canvasPosition();
  const promptAnalysis = referencePromptAnalysis(
    state.prompt[media],
    assets.length,
    media,
  );
  const videoPlan =
    media === "video"
      ? videoReferencePlan(
          assets.map((asset) => referenceRole(asset, "video")),
          technique?.reference_mode,
        )
      : null;
  if (videoPlan?.error) throw new Error(videoPlan.error);
  for (let index = 0; index < assets.length; index += 1) {
    const asset = assets[index];
    const role = referenceRole(asset, media);
    const row = {
      assetId: assetId(asset),
      ordinal: index + 1,
      role,
      mention: promptAnalysis.rows[index]?.kind ?? "context",
      connected: false,
      inputSlot: "",
      error: "",
    };
    rows.push(row);
    let assetNode;
    try {
      assetNode = await createAssetNode(asset, [
        base[0] - 330,
        base[1] + index * 150,
      ]);
    } catch (error) {
      row.error = error?.message || `Could not add ${assetName(asset)}.`;
      warnings.push(row.error);
      break;
    }
    await waitForPaint();
    let targets;
    const videoTarget = videoPlan?.targets[index];
    if (media === "video" && videoTarget === "last_frame")
      targets = ["last_frame"];
    else if (media === "video" && videoTarget === "first_frame")
      targets = ["first_frame"];
    else if (media === "video")
      targets = ["reference_images", "reference_image", "input_references"];
    else
      targets = [
        "reference_images",
        "reference_image",
        "input_references",
        "first_frame",
      ];
    let target = inputIndex(generationNode, targets);
    if (target < 0) {
      await waitForPaint();
      target = inputIndex(generationNode, targets);
    }
    const source = outputIndex(assetNode, "IMAGE");
    if (target < 0 || source < 0 || typeof assetNode.connect !== "function") {
      row.error = `${assetName(asset)} was added beside the generation node, but ComfyUI could not connect it automatically. Drag its image output to the reference input.`;
      warnings.push(row.error);
      continue;
    }
    try {
      assetNode.connect(source, generationNode, target);
      connected += 1;
      row.connected = true;
      row.inputSlot = normalizeSlotName(generationNode.inputs?.[target]?.name);
      await waitForPaint();
    } catch {
      row.error = `${assetName(asset)} was added but could not be wired automatically. Connect it manually on the canvas.`;
      warnings.push(row.error);
    }
  }
  return { connected, warnings, rows };
}

function selectCanvasNode(node) {
  try {
    app?.canvas?.selectNode?.(node, false);
    app?.canvas?.setDirty?.(true, true);
  } catch {
    node?.setDirtyCanvas?.(true, true);
  }
}

async function addGenerationNode() {
  const media = state.media;
  const prompt = state.prompt[media].trim();
  if (!prompt)
    throw new Error(
      "Write a creative direction first. The prompt cannot be empty.",
    );
  const promptAnalysis = referencePromptAnalysis(
    prompt,
    selectedAssetsInOrder().length,
    media,
  );
  if (promptAnalysis.error) throw new Error(promptAnalysis.error);
  const model = selectedModelRecord(media);
  if (!model)
    throw new Error(
      `No compatible ${media} model is available. Refresh the catalogue or choose a model in Model Explorer.`,
    );
  if (state.selectedAssets.size && !supportsReferences(model))
    throw new Error(
      `${modelName(model)} does not advertise reference-image support. Choose Auto or a model marked References.`,
    );
  const technique = state.techniques.find(
    (item) => item.id === state.activeTechnique,
  );
  if (media === "video") {
    const plan = videoReferencePlan(
      selectedAssetsInOrder().map((asset) => referenceRole(asset, "video")),
      technique?.reference_mode,
    );
    if (plan.error) throw new Error(plan.error);
  }
  const node = createGraphNode([
    media === "image" ? "OpenRouterStudioImage" : "OpenRouterStudioVideo",
  ]);
  await setWidget(node, ["model"], modelId(model), { required: true });
  await waitForPaint();
  await setWidget(node, ["prompt"], prompt, { required: true });
  const format = state.format[media];
  const adjustments = [];
  if (!(await setWidget(node, ["aspect_ratio"], String(format.aspect_ratio))))
    adjustments.push("format");
  if (!(await setWidget(node, ["resolution"], String(format.resolution))))
    adjustments.push("resolution");
  if (media === "image") {
    if (
      !(await setWidget(node, ["output_format"], String(format.output_format)))
    )
      adjustments.push("file type");
  } else if (!(await setWidget(node, ["duration"], Number(format.duration))))
    adjustments.push("duration");
  const references = await connectAssetReferences(node, media, technique);
  const manifest = references.rows
    .filter((row) => row.connected)
    .map((row) => ({
      asset_id: row.assetId,
      ordinal: row.ordinal,
      role: row.role,
      mention: row.mention,
      input_slot: row.inputSlot,
    }));
  if (manifest.length)
    await setWidget(
      node,
      ["studio_reference_manifest"],
      JSON.stringify(manifest),
    );
  const sink = await attachExecutionSink(node, media, modelName(model));
  rememberModel(modelId(model));
  selectCanvasNode(node);
  return { node, sink, model, references, adjustments };
}

function modelSupportsCapability(model, capability) {
  const cap = String(capability).toLowerCase();
  const mediaOutputs = architectureModalities(model, "output");
  if (cap === "image-generation")
    return mediaOutputs.has("image") || !mediaOutputs.size;
  if (cap === "video-generation")
    return (
      mediaOutputs.has("video") ||
      Boolean(model?.supported_durations) ||
      durationValues(model).length > 0
    );
  if (
    [
      "image-reference",
      "optional-image-reference",
      "image-editing",
      "reference-fidelity",
      "image-to-video",
    ].includes(cap)
  )
    return supportsReferences(model);
  if (cap === "first-frame") {
    const frames = enumValues(
      model,
      "supported_frame_images",
      "supported_frame_types",
      "frame_types",
    );
    return frames.includes("first_frame");
  }
  if (cap === "last-frame") {
    const frames = enumValues(
      model,
      "supported_frame_images",
      "supported_frame_types",
      "frame_types",
    );
    return frames.includes("last_frame");
  }
  if (cap === "aspect-ratio")
    return (
      enumValues(model, "supported_aspect_ratios", "aspect_ratio").length > 0
    );
  if (cap === "audio-reference") return supportsAudioInput(model);
  if (cap === "audio" || cap === "native-audio")
    return supportsGeneratedAudio(model);
  // Creative preferences such as prompt-adherence and high-quality are not
  // uniformly described by OpenRouter's catalogue, so they score softly below.
  return true;
}

function modelSupportsTechniqueSetting(model, key, value) {
  if (value === undefined || value === null || value === "") return true;
  if (key === "aspect_ratio") {
    const values = enumValues(model, "supported_aspect_ratios", "aspect_ratio");
    return !values.length || values.includes(String(value));
  }
  if (key === "resolution") {
    const values = enumValues(model, "supported_resolutions", "resolution");
    return !values.length || values.includes(String(value));
  }
  if (key === "duration") {
    const values = durationValues(model);
    return !values.length || values.includes(Number(value));
  }
  if (key === "generate_audio") {
    const enabled = value === true || String(value).toLowerCase() === "true";
    return !enabled || supportsGeneratedAudio(model);
  }
  return true;
}

function techniqueModel(modelSpec, extraRequires = [], desiredWidgets = {}) {
  const media = modelSpec?.media === "video" ? "video" : "image";
  const requires = [
    ...new Set([
      ...(Array.isArray(modelSpec?.requires) ? modelSpec.requires : []),
      ...extraRequires,
    ]),
  ];
  const prefers = Array.isArray(modelSpec?.prefers) ? modelSpec.prefers : [];
  const current =
    state.selectedModel[media] === "auto"
      ? null
      : byId(media, state.selectedModel[media]);
  const hardSettings = [
    "aspect_ratio",
    "resolution",
    "duration",
    "generate_audio",
  ];
  const compatible = (model) =>
    !model?.deprecated &&
    requires.every((capability) =>
      modelSupportsCapability(model, capability),
    ) &&
    hardSettings.every((key) =>
      modelSupportsTechniqueSetting(model, key, desiredWidgets[key]),
    );
  if (current && compatible(current)) return current;
  const candidates = modelsForMedia(media).filter(compatible);
  return (
    candidates
      .map((model, index) => {
        let score = Math.max(0, 20 - index * 0.03);
        for (const capability of prefers) {
          if (modelSupportsCapability(model, capability)) score += 8;
          if (capability === "fast" && isFastModel(model)) score += 24;
          if (capability === "high-quality" && !isFastModel(model)) score += 4;
        }
        if (
          requires.includes("first-frame") &&
          modelSupportsCapability(model, "first-frame")
        )
          score += 18;
        if (
          requires.includes("last-frame") &&
          modelSupportsCapability(model, "last-frame")
        )
          score += 24;
        if (requires.includes("image-reference") && supportsReferences(model))
          score += 12;
        for (const key of hardSettings) {
          if (
            desiredWidgets[key] !== undefined &&
            modelSupportsTechniqueSetting(model, key, desiredWidgets[key])
          )
            score += 10;
        }
        return { model, score };
      })
      .sort((a, b) => b.score - a.score)[0]?.model ?? null
  );
}

function substituteTechniqueValue(value, inputs, settings) {
  if (Array.isArray(value))
    return value.map((item) =>
      substituteTechniqueValue(item, inputs, settings),
    );
  if (value && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value).map(([key, item]) => [
        key,
        substituteTechniqueValue(item, inputs, settings),
      ]),
    );
  if (typeof value !== "string") return value;
  const exact = value.match(/^\{\{(inputs|settings)\.([a-zA-Z0-9_]+)\}\}$/);
  if (exact)
    return exact[1] === "inputs"
      ? (inputs[exact[2]] ?? "")
      : (settings[exact[2]] ?? "");
  return value.replace(
    /\{\{(inputs|settings)\.([a-zA-Z0-9_]+)\}\}/g,
    (_match, scope, key) =>
      String(scope === "inputs" ? (inputs[key] ?? "") : (settings[key] ?? "")),
  );
}

function validateTechniqueInputs(technique) {
  const missing = [];
  for (const descriptor of technique.required_inputs ?? []) {
    const value = state.techniqueInputs[descriptor.id];
    let present = true;
    if (["image", "video", "text", "select"].includes(descriptor.type))
      present = String(value ?? "").trim().length > 0;
    else if (descriptor.type === "images")
      present = Array.isArray(value) && value.length > 0;
    else if (descriptor.type === "number")
      present = Number.isFinite(Number(value));
    if (!present) missing.push(descriptor.label);
    if (["image", "images"].includes(descriptor.type)) {
      const ids = Array.isArray(value) ? value : value ? [value] : [];
      if (
        ids.some(
          (id) => !state.assets.some((asset) => assetId(asset) === String(id)),
        )
      )
        missing.push(`${descriptor.label} (asset no longer exists)`);
    }
  }
  if (missing.length)
    throw new Error(
      `Complete the required recipe inputs: ${[...new Set(missing)].join(", ")}.`,
    );
}

async function connectTechniqueLinks(technique, nodesById, anchor) {
  const assetNodes = new Map();
  const warnings = [];
  let expected = 0;
  let connected = 0;
  const links = technique.graph?.links ?? [];
  for (const link of links) {
    const inputId = link?.from?.id;
    const raw = state.techniqueInputs[inputId];
    const assetIds = Array.isArray(raw) ? raw : raw ? [raw] : [];
    if (!assetIds.length) continue;
    for (let assetOffset = 0; assetOffset < assetIds.length; assetOffset += 1) {
      expected += 1;
      const id = String(assetIds[assetOffset]);
      const asset = state.assets.find((item) => assetId(item) === id);
      const targetNode = nodesById.get(link?.to?.node);
      if (!asset || !targetNode) {
        warnings.push(`Recipe reference ${inputId} could not be resolved.`);
        continue;
      }
      const assetKey = `${inputId}:${id}`;
      let assetNode = assetNodes.get(assetKey);
      if (!assetNode) {
        try {
          assetNode = await createAssetNode(asset, [
            anchor[0] - 350 - assetOffset * 45,
            anchor[1] + assetNodes.size * 150,
          ]);
          assetNodes.set(assetKey, assetNode);
        } catch (error) {
          warnings.push(
            error?.message || `Could not load ${assetName(asset)}.`,
          );
          continue;
        }
      }
      await waitForPaint();
      const targetIndex = inputIndex(targetNode, [link.to.input]);
      const sourceIndex = outputIndex(assetNode, "IMAGE");
      if (
        targetIndex < 0 ||
        sourceIndex < 0 ||
        typeof assetNode.connect !== "function"
      ) {
        warnings.push(
          `${assetName(asset)} was added, but ${link.to.input} on ${targetNode.title} could not be connected.`,
        );
        continue;
      }
      try {
        assetNode.connect(sourceIndex, targetNode, targetIndex);
        connected += 1;
      } catch {
        warnings.push(
          `${assetName(asset)} could not be wired to ${targetNode.title}.`,
        );
      }
    }
  }
  return { expected, connected, warnings };
}

async function instantiateTechniqueGraph(technique) {
  validateTechniqueInputs(technique);
  if (!technique.graph?.nodes?.length)
    throw new Error(
      "This technique does not include an editable graph. Refresh the local technique catalogue.",
    );
  const graphNodes = technique.graph.nodes;
  const minX = Math.min(
    ...graphNodes.map((node) => Number(node.position?.[0] ?? 0)),
  );
  const minY = Math.min(
    ...graphNodes.map((node) => Number(node.position?.[1] ?? 0)),
  );
  const anchor = canvasPosition();
  const nodesById = new Map();
  const sinksById = new Map();
  const selectedModels = [];
  const adjustments = new Set();
  for (const recipeNode of graphNodes) {
    const linkedCapabilities = (technique.graph?.links ?? [])
      .filter(
        (link) =>
          link?.to?.node === recipeNode.id &&
          state.techniqueInputs[link?.from?.id],
      )
      .map((link) =>
        link?.to?.input === "first_frame"
          ? "first-frame"
          : link?.to?.input === "last_frame"
            ? "last-frame"
            : "image-reference",
      );
    const resolvedWidgets = Object.fromEntries(
      Object.entries(recipeNode.widgets ?? {}).map(([widgetName, rawValue]) => [
        widgetName,
        substituteTechniqueValue(
          rawValue,
          state.techniqueInputs,
          state.techniqueSettings,
        ),
      ]),
    );
    const model = techniqueModel(
      recipeNode.model,
      linkedCapabilities,
      resolvedWidgets,
    );
    if (!model)
      throw new Error(
        `No live ${recipeNode.model?.media ?? "generation"} model satisfies the ${recipeNode.title} recipe. Refresh the catalogue or install a compatible model endpoint.`,
      );
    const position = [
      anchor[0] + Number(recipeNode.position?.[0] ?? minX) - minX,
      anchor[1] + Number(recipeNode.position?.[1] ?? minY) - minY,
    ];
    const node = createGraphNode([recipeNode.type], position);
    node.title = recipeNode.title;
    nodesById.set(recipeNode.id, node);
    selectedModels.push(model);
    await setWidget(node, ["model"], modelId(model), { required: true });
    await waitForPaint();
    for (const [widgetName, value] of Object.entries(resolvedWidgets)) {
      const applied = await setWidget(node, [widgetName], value, {
        required: widgetName === "prompt",
      });
      if (
        !applied &&
        [
          "aspect_ratio",
          "resolution",
          "duration",
          "quality",
          "output_format",
          "generate_audio",
        ].includes(widgetName)
      )
        adjustments.add(widgetName.replaceAll("_", " "));
    }
    rememberModel(modelId(model));
  }
  const outputOffsets = new Map();
  for (const descriptor of technique.graph?.outputs ?? []) {
    const generationNode = nodesById.get(descriptor.node);
    if (!generationNode) {
      throw new Error(
        `Recipe output ${descriptor.label ?? descriptor.id} points to a missing node.`,
      );
    }
    const offset = outputOffsets.get(descriptor.node) ?? 0;
    const sink = await attachExecutionSink(
      generationNode,
      descriptor.media === "video" ? "video" : "image",
      descriptor.label ?? descriptor.id,
      [descriptor.output],
      offset * 150,
    );
    outputOffsets.set(descriptor.node, offset + 1);
    sinksById.set(descriptor.id, sink);
  }
  if (!sinksById.size) {
    throw new Error(
      "This recipe declares no executable outputs. Nothing was queued.",
    );
  }
  const references = await connectTechniqueLinks(technique, nodesById, anchor);
  const first = nodesById.values().next().value;
  if (first) selectCanvasNode(first);
  return {
    nodesById,
    sinksById,
    references,
    selectedModels,
    adjustments: [...adjustments],
  };
}

async function createTechniqueFromStudio(technique, shouldQueue) {
  if (state.creating) return;
  state.creating = true;
  const graph = app?.canvas?.graph ?? app?.graph ?? app?.rootGraph;
  const nodesBeforeBuild = new Set(graph?._nodes ?? []);
  let buildComplete = false;
  setActionMessage(
    `Building ${technique.title} as an editable ComfyUI subgraph…`,
    "status",
  );
  try {
    const result = await instantiateTechniqueGraph(technique);
    buildComplete = true;
    if (result.references.connected < result.references.expected) {
      const detail =
        result.references.warnings[0] ||
        "One or more recipe references could not be connected.";
      if (shouldQueue)
        throw new Error(
          `${detail} The complete subgraph is on the canvas but was not queued, so no incomplete generation is submitted.`,
        );
      toast(detail, "error");
    }
    if (shouldQueue) {
      setActionMessage(
        `Queueing ${result.nodesById.size} recipe nodes…`,
        "status",
      );
      await queueStudioNodes([...result.sinksById.values()]);
      const adjustment = result.adjustments.length
        ? ` Model defaults were used for unsupported ${result.adjustments.join(", ")}.`
        : "";
      setActionMessage(
        `${technique.title} queued. Follow each take in the Job & Asset Center.${adjustment}`,
        "success",
      );
      toast(
        `${technique.title} queued as ${result.nodesById.size} editable generation nodes.`,
        "success",
      );
      await loadJobs().catch(() => {});
      renderRail();
    } else {
      setActionMessage("Subgraph added without generating.", "success");
      closeWorkspace();
    }
  } catch (error) {
    if (!buildComplete && graph?.remove) {
      for (const node of [...(graph._nodes ?? [])]) {
        if (!nodesBeforeBuild.has(node)) graph.remove(node);
      }
    }
    setActionMessage(
      error?.message || "The technique subgraph could not be prepared.",
      "error",
    );
  } finally {
    state.creating = false;
    document
      .querySelectorAll(`#${WORKSPACE_ID} .orsw-actions button`)
      .forEach((item) => {
        item.disabled = false;
      });
  }
}

async function createFromStudio(shouldQueue) {
  if (state.creating) return;
  state.creating = true;
  setActionMessage(
    shouldQueue
      ? "Preparing the editable node and references…"
      : "Opening an editable node on the canvas…",
    "status",
  );
  try {
    const result = await addGenerationNode();
    if (
      state.selectedAssets.size &&
      result.references.connected < state.selectedAssets.size
    ) {
      const detail =
        result.references.warnings[0] ||
        "One or more references could not be connected automatically.";
      if (shouldQueue)
        throw new Error(
          `${detail} The node was left on the canvas and was not queued, so you can repair the connection without spending credits.`,
        );
      toast(detail, "error");
    }
    if (shouldQueue) {
      setActionMessage(`Queueing ${modelName(result.model)}…`, "status");
      await queueStudioNodes([result.sink]);
      const adjustment = result.adjustments.length
        ? ` ${modelName(result.model)} uses its own default for ${result.adjustments.join(", ")}.`
        : "";
      setActionMessage(
        `Queued. Track progress in the Job & Asset Center.${adjustment}`,
        "success",
      );
      toast("Generation queued through your OpenRouter account.", "success");
      await loadJobs().catch(() => {});
      renderRail();
    } else {
      setActionMessage(
        "Node added without generating. Advanced model controls are ready on the canvas.",
        "success",
      );
      closeWorkspace();
    }
  } catch (error) {
    setActionMessage(
      error?.message ||
        "The node could not be prepared. Check the ComfyUI console for details.",
      "error",
    );
  } finally {
    state.creating = false;
    const createButton = document.querySelector(
      `#${WORKSPACE_ID} .orsw-primary`,
    );
    if (createButton) {
      createButton.disabled = false;
      createButton.textContent = `Create ${state.media}`;
    }
  }
}

async function openResumeNode(job) {
  try {
    const node = createGraphNode(["OpenRouterStudioResumeVideo"]);
    const identifier = String(job?.local_job_id ?? job?.provider_job_id ?? "");
    await setWidget(
      node,
      [
        "job_id",
        "job_identifier",
        "identifier",
        "local_job_id",
        "provider_job_id",
      ],
      identifier,
      { required: true },
    );
    selectCanvasNode(node);
    closeWorkspace();
  } catch (error) {
    toast(error?.message || "Could not add a Resume Video node.", "error");
  }
}

async function handleAssetCanvasDrop(event) {
  const types = [...(event.dataTransfer?.types ?? [])];
  if (!types.includes(ASSET_DRAG_TYPE)) return;
  event.preventDefault();
  const id = event.dataTransfer.getData(ASSET_DRAG_TYPE);
  const asset = state.assets.find((item) => assetId(item) === id);
  if (!asset) return;
  try {
    const node = await createAssetNode(
      asset,
      canvasPosition([event.clientX, event.clientY]),
    );
    selectCanvasNode(node);
    closeWorkspace();
  } catch (error) {
    toast(
      error?.message || "The asset could not be added to the ComfyUI canvas.",
      "error",
    );
  }
}

async function openAssetOnCanvas(asset) {
  try {
    const node = await createAssetNode(asset);
    selectCanvasNode(node);
    closeWorkspace();
  } catch (error) {
    toast(
      error?.message || "The asset could not be added to the ComfyUI canvas.",
      "error",
    );
  }
}

function imageFromBlob(blob, objectUrls) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    objectUrls.push(url);
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () =>
      reject(new Error("The image could not be decoded by this browser."));
    image.src = url;
  });
}

async function fetchImage(url, objectUrls) {
  const response = await apiRequest(url.replace(API_ROOT, ""), {
    cache: "no-store",
  });
  if (!response.ok)
    throw new Error(`The asset image is unavailable (${response.status}).`);
  return imageFromBlob(await response.blob(), objectUrls);
}

function editorLayerId() {
  return `layer-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

async function openEditor(asset) {
  if (!assetId(asset)) {
    toast("This asset has no local identifier and cannot be edited.", "error");
    return;
  }
  const returnFocus = document.activeElement;
  const objectUrls = [];
  try {
    const image = await fetchImage(assetImageUrl(asset), objectUrls);
    const width = image.naturalWidth || image.width;
    const height = image.naturalHeight || image.height;
    if (!width || !height)
      throw new Error("The asset has no readable dimensions.");
    if (width > 8192 || height > 8192 || width * height > 24_000_000)
      throw new Error(
        "This image is too large for safe browser editing. Resize it below 8,192 px and 24 megapixels first.",
      );
    const maskCanvas = document.createElement("canvas");
    maskCanvas.width = width;
    maskCanvas.height = height;
    state.editor = {
      asset,
      width,
      height,
      originalWidth: width,
      originalHeight: height,
      layers: [
        {
          id: editorLayerId(),
          name: assetName(asset),
          image,
          x: 0,
          y: 0,
          width,
          height,
          opacity: 1,
          visible: true,
          base: true,
        },
      ],
      activeLayerId: null,
      tool: "move",
      brushSize: Math.max(8, Math.round(Math.min(width, height) * 0.035)),
      outpaintPadding: Math.max(32, Math.round(Math.min(width, height) * 0.08)),
      crop: null,
      maskCanvas,
      maskPainted: false,
      pointer: null,
      objectUrls,
      returnFocus,
      saving: false,
      operations: [],
    };
    state.editor.activeLayerId = state.editor.layers[0].id;
    renderEditor();
  } catch (error) {
    objectUrls.forEach((url) => URL.revokeObjectURL(url));
    toast(
      error?.message || "The image editor could not open this asset.",
      "error",
    );
  }
}

function closeEditor() {
  const editor = state.editor;
  if (!editor || editor.saving) return;
  const workspace = document.getElementById(WORKSPACE_ID);
  const returnTarget = editor.returnFocus?.isConnected
    ? editor.returnFocus
    : (workspace?.querySelector('[role="tab"][aria-selected="true"]') ??
      workspace?.querySelector("button"));
  document.querySelector(".orsw-editor")?.remove();
  editor.objectUrls?.forEach((url) => URL.revokeObjectURL(url));
  window.removeEventListener("resize", resizeEditorStage);
  state.editor = null;
  returnTarget?.focus?.();
}

function renderEditor() {
  document.querySelector(".orsw-editor")?.remove();
  const editor = state.editor;
  if (!editor) return;
  const root = dom("section", {
    className: "orsw-editor",
    role: "dialog",
    ariaModal: "true",
    ariaLabelledby: "orsw-editor-title",
    tabIndex: -1,
  });
  const title = dom(
    "div",
    { className: "orsw-editor__title" },
    dom("strong", { id: "orsw-editor-title", text: assetName(editor.asset) }),
    dom("small", { text: "Crop, layers & inpaint-mask preparation" }),
  );
  const tools = dom("div", {
    className: "orsw-editor__tools",
    role: "toolbar",
    ariaLabel: "Image editing tools",
  });
  for (const [id, label, shortcut] of [
    ["move", "Move", "V"],
    ["crop", "Crop", "C"],
    ["mask", "Mask", "B"],
  ]) {
    tools.append(
      button(`${label}  ${shortcut}`, "", () => setEditorTool(id), {
        ariaPressed: String(editor.tool === id),
        title: `${label} tool (${shortcut})`,
      }),
    );
  }
  const barActions = dom(
    "div",
    { className: "orsw-editor__bar-actions" },
    button("Close", "orsw-secondary", closeEditor),
  );
  const bar = dom(
    "header",
    { className: "orsw-editor__bar" },
    title,
    tools,
    barActions,
  );

  const layerSide = dom(
    "aside",
    { className: "orsw-editor__side", ariaLabel: "Layers" },
    dom("h3", { text: "Layers" }),
    dom("div", { dataset: { editorLayers: "" } }),
    uploadLayerButton(),
  );
  const stageWrap = dom("div", {
    className: "orsw-editor__stage-wrap",
    dataset: { editorStageWrap: "" },
  });
  const stage = dom("div", {
    className: "orsw-editor__stage",
    dataset: { editorStage: "" },
    ariaLabel: "Image editing canvas",
  });
  const composite = dom("canvas", {
    dataset: { editorComposite: "" },
    ariaHidden: "true",
  });
  const mask = dom("canvas", {
    dataset: { editorMask: "" },
    ariaHidden: "true",
  });
  const overlay = dom("canvas", {
    dataset: { editorOverlay: "" },
    tabIndex: 0,
    role: "application",
    ariaLabel: "Editable image canvas. Use Move, Crop, or Mask tools.",
  });
  stage.append(composite, mask, overlay);
  stageWrap.append(stage);
  attachEditorPointerEvents(overlay);
  const controlSide = dom(
    "aside",
    { className: "orsw-editor__side", ariaLabel: "Tool options" },
    dom("h3", { text: "Workbench" }),
    editorControls(),
  );
  const body = dom(
    "div",
    { className: "orsw-editor__body" },
    layerSide,
    stageWrap,
    controlSide,
  );
  const footer = dom(
    "footer",
    { className: "orsw-editor__footer" },
    dom("p", { dataset: { editorDimensions: "" } }),
    dom(
      "div",
      { className: "orsw-editor__footer-actions" },
      button("Save asset", "orsw-secondary", () => void saveEditor("asset")),
      button(
        "Save & Canvas",
        "orsw-secondary",
        () => void saveEditor("canvas"),
      ),
      button("Save & use", "orsw-primary", () => void saveEditor("reference"), {
        dataset: { editorSave: "" },
      }),
    ),
  );
  root.append(bar, body, footer);
  root.addEventListener("keydown", handleEditorKeys);
  document.body.append(root);
  renderEditorLayerList();
  configureEditorCanvases();
  renderEditorCanvases();
  resizeEditorStage();
  window.addEventListener("resize", resizeEditorStage);
  requestAnimationFrame(() => root.focus());
}

function uploadLayerButton() {
  const input = dom("input", {
    type: "file",
    accept: "image/*",
    ariaLabel: "Add image layer",
    onChange: async (event) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (!file || !state.editor) return;
      try {
        const image = await imageFromBlob(file, state.editor.objectUrls);
        const scale = Math.min(
          1,
          (state.editor.width * 0.56) / image.naturalWidth,
          (state.editor.height * 0.56) / image.naturalHeight,
        );
        const width = Math.max(1, Math.round(image.naturalWidth * scale));
        const height = Math.max(1, Math.round(image.naturalHeight * scale));
        const layer = {
          id: editorLayerId(),
          name: file.name || "Image layer",
          image,
          x: Math.round((state.editor.width - width) / 2),
          y: Math.round((state.editor.height - height) / 2),
          width,
          height,
          opacity: 1,
          visible: true,
          base: false,
        };
        state.editor.layers.push(layer);
        state.editor.activeLayerId = layer.id;
        state.editor.operations.push("layer");
        state.editor.tool = "move";
        renderEditorLayerList();
        renderEditorCanvases();
      } catch (error) {
        toast(error?.message || "That layer could not be added.", "error");
      }
    },
  });
  const control = dom(
    "label",
    {
      className: "orsw-secondary orsw-upload",
      style: { display: "grid", placeItems: "center", marginTop: "13px" },
      tabIndex: 0,
    },
    "+ Add image layer",
    input,
  );
  control.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      input.click();
    }
  });
  return control;
}

function editorControls() {
  const editor = state.editor;
  const controls = dom("div", { className: "orsw-editor__controls" });
  const brushInput = dom("input", {
    className: "orsw-input",
    type: "range",
    min: 2,
    max: Math.max(64, Math.round(Math.min(editor.width, editor.height) * 0.2)),
    value: editor.brushSize,
    ariaLabel: "Mask brush size",
    onInput: (event) => {
      editor.brushSize = Number(event.target.value);
    },
  });
  controls.append(
    dom(
      "section",
      {},
      dom("h4", { text: "Inpaint / removal mask" }),
      dom("p", {
        text: "Paint the area to change. Save & Canvas exposes the image and mask as native Comfy outputs for an inpaint workflow.",
      }),
      brushInput,
      dom(
        "div",
        { className: "orsw-card-actions" },
        button("Mask all", "orsw-small", () => {
          const context = editor.maskCanvas.getContext("2d");
          context.fillStyle = "white";
          context.fillRect(0, 0, editor.width, editor.height);
          editor.maskPainted = true;
          if (!editor.operations.includes("mask"))
            editor.operations.push("mask");
          renderEditorCanvases();
        }),
        button("Clear mask", "orsw-small", () => {
          editor.maskCanvas
            .getContext("2d")
            .clearRect(0, 0, editor.width, editor.height);
          editor.maskPainted = false;
          editor.operations = editor.operations.filter(
            (value) => value !== "mask",
          );
          renderEditorCanvases();
        }),
      ),
    ),
  );
  const padding = dom("input", {
    className: "orsw-input",
    type: "number",
    min: 0,
    max: 2048,
    step: 8,
    value: editor.outpaintPadding,
    ariaLabel: "Outpaint padding in pixels",
    onInput: (event) => {
      editor.outpaintPadding = Math.max(0, Number(event.target.value) || 0);
    },
  });
  controls.append(
    dom(
      "section",
      {},
      dom("h4", { text: "Outpaint canvas" }),
      dom("p", {
        text: "Add transparent space on every side. The original image remains a layer.",
      }),
      padding,
      button("Expand all sides", "orsw-small", applyOutpaint),
    ),
  );
  const opacity = dom("input", {
    className: "orsw-input",
    type: "range",
    min: 0,
    max: 1,
    step: 0.01,
    value: activeEditorLayer()?.opacity ?? 1,
    dataset: { editorOpacity: "" },
    ariaLabel: "Active layer opacity",
    onInput: (event) => {
      const layer = activeEditorLayer();
      if (!layer) return;
      layer.opacity = Number(event.target.value);
      renderEditorCanvases();
    },
  });
  controls.append(
    dom(
      "section",
      {},
      dom("h4", { text: "Active layer" }),
      dom("p", {
        text: "Move the selected layer on canvas or tune its opacity.",
      }),
      opacity,
      dom(
        "div",
        { className: "orsw-card-actions" },
        button("Move up", "orsw-small", () => moveEditorLayer(1)),
        button("Move down", "orsw-small", () => moveEditorLayer(-1)),
        button("Remove", "orsw-small", removeEditorLayer),
      ),
    ),
  );
  controls.append(
    dom(
      "section",
      {},
      dom("h4", { text: "Crop selection" }),
      dom("p", {
        text: "Choose Crop, then drag on the image. Saving exports only the selected region.",
      }),
      button("Clear crop", "orsw-small", () => {
        editor.crop = null;
        editor.operations = editor.operations.filter(
          (value) => value !== "crop",
        );
        renderEditorCanvases();
      }),
    ),
  );
  return controls;
}

function setEditorTool(tool) {
  if (!state.editor) return;
  state.editor.tool = tool;
  document
    .querySelectorAll(".orsw-editor__tools button")
    .forEach((item) =>
      item.setAttribute(
        "aria-pressed",
        String(item.textContent.trim().toLowerCase().startsWith(tool)),
      ),
    );
  const canvas = document.querySelector("[data-editor-overlay]");
  if (canvas)
    canvas.style.cursor =
      tool === "mask" ? "crosshair" : tool === "crop" ? "crosshair" : "move";
  canvas?.focus();
}

function activeEditorLayer() {
  return (
    state.editor?.layers.find(
      (layer) => layer.id === state.editor.activeLayerId,
    ) ?? null
  );
}

function renderEditorLayerList() {
  const host = document.querySelector("[data-editor-layers]");
  const editor = state.editor;
  if (!host || !editor) return;
  const list = dom("div", { className: "orsw-layer-list" });
  [...editor.layers].reverse().forEach((layer) => {
    const visibility = dom("input", {
      type: "checkbox",
      checked: layer.visible,
      ariaLabel: `${layer.visible ? "Hide" : "Show"} ${layer.name}`,
      onChange: (event) => {
        layer.visible = event.target.checked;
        renderEditorCanvases();
      },
    });
    list.append(
      dom(
        "div",
        {
          className: "orsw-layer",
          dataset: { active: String(layer.id === editor.activeLayerId) },
        },
        visibility,
        button(layer.name, "", () => {
          editor.activeLayerId = layer.id;
          renderEditorLayerList();
          const opacity = document.querySelector("[data-editor-opacity]");
          if (opacity) opacity.value = String(layer.opacity);
        }),
        dom("span", {
          className: "orsw-badge",
          text: layer.base ? "base" : "layer",
        }),
      ),
    );
  });
  host.replaceChildren(list);
}

function moveEditorLayer(delta) {
  const editor = state.editor;
  const layer = activeEditorLayer();
  if (!editor || !layer) return;
  const index = editor.layers.indexOf(layer);
  const next = Math.max(0, Math.min(editor.layers.length - 1, index + delta));
  if (next === index) return;
  editor.layers.splice(index, 1);
  editor.layers.splice(next, 0, layer);
  editor.operations.push("layers");
  renderEditorLayerList();
  renderEditorCanvases();
}

function removeEditorLayer() {
  const editor = state.editor;
  const layer = activeEditorLayer();
  if (!editor || !layer || layer.base) {
    toast(
      "The base layer is preserved. Hide it if you do not want it in the export.",
      "error",
    );
    return;
  }
  editor.layers = editor.layers.filter((item) => item.id !== layer.id);
  editor.activeLayerId = editor.layers.at(-1)?.id ?? null;
  editor.operations.push("layers");
  renderEditorLayerList();
  renderEditorCanvases();
}

function configureEditorCanvases() {
  const editor = state.editor;
  if (!editor) return;
  for (const canvas of document.querySelectorAll(
    "[data-editor-composite], [data-editor-mask], [data-editor-overlay]",
  )) {
    canvas.width = editor.width;
    canvas.height = editor.height;
  }
}

function renderComposite(target) {
  const editor = state.editor;
  const canvas = target ?? document.querySelector("[data-editor-composite]");
  if (!editor || !canvas) return canvas;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (const layer of editor.layers) {
    if (!layer.visible) continue;
    ctx.save();
    ctx.globalAlpha = layer.opacity;
    ctx.drawImage(layer.image, layer.x, layer.y, layer.width, layer.height);
    ctx.restore();
  }
  return canvas;
}

function normalizedCrop() {
  const editor = state.editor;
  const crop = editor?.crop;
  if (!editor || !crop) return null;
  const x = Math.max(0, Math.min(crop.x, crop.x + crop.width));
  const y = Math.max(0, Math.min(crop.y, crop.y + crop.height));
  const right = Math.min(editor.width, Math.max(crop.x, crop.x + crop.width));
  const bottom = Math.min(
    editor.height,
    Math.max(crop.y, crop.y + crop.height),
  );
  const width = Math.round(right - x);
  const height = Math.round(bottom - y);
  return width >= 4 && height >= 4
    ? { x: Math.round(x), y: Math.round(y), width, height }
    : null;
}

function renderEditorCanvases() {
  const editor = state.editor;
  if (!editor) return;
  renderComposite();
  const maskPreview = document.querySelector("[data-editor-mask]");
  if (maskPreview) {
    const ctx = maskPreview.getContext("2d");
    ctx.clearRect(0, 0, editor.width, editor.height);
    ctx.drawImage(editor.maskCanvas, 0, 0);
    ctx.globalCompositeOperation = "source-in";
    ctx.fillStyle = "rgba(255, 94, 91, .52)";
    ctx.fillRect(0, 0, editor.width, editor.height);
    ctx.globalCompositeOperation = "source-over";
  }
  const overlay = document.querySelector("[data-editor-overlay]");
  if (overlay) {
    const ctx = overlay.getContext("2d");
    ctx.clearRect(0, 0, editor.width, editor.height);
    const crop = normalizedCrop();
    if (crop) {
      ctx.fillStyle = "rgba(0,0,0,.48)";
      ctx.fillRect(0, 0, editor.width, editor.height);
      ctx.clearRect(crop.x, crop.y, crop.width, crop.height);
      ctx.strokeStyle = "#f2b743";
      ctx.lineWidth = Math.max(1, editor.width / 900);
      ctx.setLineDash([
        Math.max(4, editor.width / 140),
        Math.max(3, editor.width / 220),
      ]);
      ctx.strokeRect(crop.x, crop.y, crop.width, crop.height);
    }
    const layer = activeEditorLayer();
    if (editor.tool === "move" && layer) {
      ctx.strokeStyle = "rgba(109,216,232,.9)";
      ctx.lineWidth = Math.max(1, editor.width / 1000);
      ctx.setLineDash([
        Math.max(3, editor.width / 240),
        Math.max(3, editor.width / 240),
      ]);
      ctx.strokeRect(layer.x, layer.y, layer.width, layer.height);
    }
  }
  const dimensions = document.querySelector("[data-editor-dimensions]");
  const crop = normalizedCrop();
  if (dimensions)
    dimensions.textContent = crop
      ? `Export crop ${crop.width} × ${crop.height}px · original preserved`
      : `Canvas ${editor.width} × ${editor.height}px · original preserved`;
}

function resizeEditorStage() {
  const editor = state.editor;
  const wrap = document.querySelector("[data-editor-stage-wrap]");
  const stage = document.querySelector("[data-editor-stage]");
  if (!editor || !wrap || !stage) return;
  const availableWidth = Math.max(120, wrap.clientWidth - 56);
  const availableHeight = Math.max(120, wrap.clientHeight - 56);
  const scale = Math.min(
    availableWidth / editor.width,
    availableHeight / editor.height,
    1,
  );
  stage.style.width = `${Math.max(80, Math.round(editor.width * scale))}px`;
  stage.style.height = `${Math.max(80, Math.round(editor.height * scale))}px`;
}

function editorPoint(event, canvas) {
  const rect = canvas.getBoundingClientRect();
  return {
    x: Math.max(
      0,
      Math.min(
        canvas.width,
        ((event.clientX - rect.left) * canvas.width) / rect.width,
      ),
    ),
    y: Math.max(
      0,
      Math.min(
        canvas.height,
        ((event.clientY - rect.top) * canvas.height) / rect.height,
      ),
    ),
  };
}

function attachEditorPointerEvents(canvas) {
  canvas.addEventListener("pointerdown", (event) => {
    const editor = state.editor;
    if (!editor || event.button !== 0) return;
    const point = editorPoint(event, canvas);
    canvas.setPointerCapture(event.pointerId);
    if (editor.tool === "crop") {
      editor.crop = { x: point.x, y: point.y, width: 0, height: 0 };
      editor.pointer = { mode: "crop", origin: point };
    } else if (editor.tool === "mask") {
      editor.pointer = { mode: "mask", previous: point };
      paintMask(point, point);
    } else {
      const layer = activeEditorLayer();
      if (!layer) return;
      editor.pointer = {
        mode: "move",
        origin: point,
        layerX: layer.x,
        layerY: layer.y,
      };
    }
    event.preventDefault();
  });
  canvas.addEventListener("pointermove", (event) => {
    const editor = state.editor;
    if (!editor?.pointer) return;
    const point = editorPoint(event, canvas);
    if (editor.pointer.mode === "crop") {
      editor.crop.width = point.x - editor.pointer.origin.x;
      editor.crop.height = point.y - editor.pointer.origin.y;
    } else if (editor.pointer.mode === "mask") {
      paintMask(editor.pointer.previous, point);
      editor.pointer.previous = point;
    } else if (editor.pointer.mode === "move") {
      const layer = activeEditorLayer();
      if (layer) {
        layer.x = Math.round(
          editor.pointer.layerX + point.x - editor.pointer.origin.x,
        );
        layer.y = Math.round(
          editor.pointer.layerY + point.y - editor.pointer.origin.y,
        );
      }
    }
    renderEditorCanvases();
    event.preventDefault();
  });
  const finish = (event) => {
    const editor = state.editor;
    if (!editor?.pointer) return;
    if (editor.pointer.mode === "crop" && normalizedCrop())
      editor.operations.push("crop");
    if (editor.pointer.mode === "move") editor.operations.push("move");
    editor.pointer = null;
    try {
      canvas.releasePointerCapture(event.pointerId);
    } catch {
      /* Pointer may already be released. */
    }
    renderEditorCanvases();
  };
  canvas.addEventListener("pointerup", finish);
  canvas.addEventListener("pointercancel", finish);
}

function paintMask(from, to) {
  const editor = state.editor;
  if (!editor) return;
  const ctx = editor.maskCanvas.getContext("2d");
  ctx.save();
  ctx.strokeStyle = "white";
  ctx.fillStyle = "white";
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.lineWidth = editor.brushSize;
  ctx.beginPath();
  ctx.moveTo(from.x, from.y);
  ctx.lineTo(to.x, to.y);
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(to.x, to.y, editor.brushSize / 2, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
  editor.maskPainted = true;
  if (!editor.operations.includes("mask")) editor.operations.push("mask");
}

function applyOutpaint() {
  const editor = state.editor;
  if (!editor) return;
  const padding = Math.round(editor.outpaintPadding);
  if (!padding) return;
  const width = editor.width + padding * 2;
  const height = editor.height + padding * 2;
  if (width > 8192 || height > 8192 || width * height > 24_000_000) {
    toast(
      "That outpaint size is too large for safe browser editing. Use less padding.",
      "error",
    );
    return;
  }
  editor.layers.forEach((layer) => {
    layer.x += padding;
    layer.y += padding;
  });
  const oldMask = editor.maskCanvas;
  const mask = document.createElement("canvas");
  mask.width = width;
  mask.height = height;
  const maskContext = mask.getContext("2d");
  maskContext.fillStyle = "white";
  maskContext.fillRect(0, 0, width, height);
  maskContext.clearRect(padding, padding, editor.width, editor.height);
  maskContext.drawImage(oldMask, padding, padding);
  editor.maskCanvas = mask;
  editor.width = width;
  editor.height = height;
  editor.crop = null;
  editor.maskPainted = true;
  editor.operations.push("outpaint");
  configureEditorCanvases();
  renderEditorCanvases();
  resizeEditorStage();
}

function handleEditorKeys(event) {
  const editor = state.editor;
  if (!editor) return;
  if (event.key === "Escape") {
    event.preventDefault();
    closeEditor();
    return;
  }
  const target = event.target;
  const typing =
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLSelectElement;
  if (!typing && ["v", "c", "b"].includes(event.key.toLowerCase())) {
    event.preventDefault();
    setEditorTool({ v: "move", c: "crop", b: "mask" }[event.key.toLowerCase()]);
    return;
  }
  if (!typing && (event.key === "[" || event.key === "]")) {
    event.preventDefault();
    editor.brushSize = Math.max(
      2,
      Math.min(
        Math.min(editor.width, editor.height) * 0.2,
        editor.brushSize * (event.key === "[" ? 0.8 : 1.25),
      ),
    );
    const range = document.querySelector(
      '.orsw-editor input[aria-label="Mask brush size"]',
    );
    if (range) range.value = String(editor.brushSize);
    return;
  }
  if (
    !typing &&
    ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)
  ) {
    const layer = activeEditorLayer();
    if (editor.tool === "move" && layer) {
      event.preventDefault();
      const delta = event.shiftKey ? 10 : 1;
      if (event.key === "ArrowLeft") layer.x -= delta;
      if (event.key === "ArrowRight") layer.x += delta;
      if (event.key === "ArrowUp") layer.y -= delta;
      if (event.key === "ArrowDown") layer.y += delta;
      if (!editor.operations.includes("move")) editor.operations.push("move");
      renderEditorCanvases();
      return;
    }
    if (editor.tool === "crop" && editor.crop) {
      event.preventDefault();
      const delta = event.shiftKey ? 10 : 1;
      if (event.altKey) {
        if (event.key === "ArrowLeft") editor.crop.width -= delta;
        if (event.key === "ArrowRight") editor.crop.width += delta;
        if (event.key === "ArrowUp") editor.crop.height -= delta;
        if (event.key === "ArrowDown") editor.crop.height += delta;
      } else {
        if (event.key === "ArrowLeft") editor.crop.x -= delta;
        if (event.key === "ArrowRight") editor.crop.x += delta;
        if (event.key === "ArrowUp") editor.crop.y -= delta;
        if (event.key === "ArrowDown") editor.crop.y += delta;
      }
      if (!editor.operations.includes("crop")) editor.operations.push("crop");
      renderEditorCanvases();
      return;
    }
  }
  if (event.key !== "Tab") return;
  const root = document.querySelector(".orsw-editor");
  const focusable = root ? focusableElements(root) : [];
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
}

function canvasBlob(canvas, type = "image/png") {
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) =>
        blob
          ? resolve(blob)
          : reject(new Error("The browser could not encode the edited image.")),
      type,
    ),
  );
}

async function editorExportBlobs() {
  const editor = state.editor;
  if (!editor) throw new Error("The image editor is closed.");
  const full = document.createElement("canvas");
  full.width = editor.width;
  full.height = editor.height;
  renderComposite(full);
  const crop = normalizedCrop() ?? {
    x: 0,
    y: 0,
    width: editor.width,
    height: editor.height,
  };
  const output = document.createElement("canvas");
  output.width = crop.width;
  output.height = crop.height;
  output
    .getContext("2d")
    .drawImage(
      full,
      crop.x,
      crop.y,
      crop.width,
      crop.height,
      0,
      0,
      crop.width,
      crop.height,
    );
  let maskBlob = null;
  if (editor.maskPainted) {
    const mask = document.createElement("canvas");
    mask.width = crop.width;
    mask.height = crop.height;
    const ctx = mask.getContext("2d");
    ctx.fillStyle = "black";
    ctx.fillRect(0, 0, mask.width, mask.height);
    ctx.drawImage(
      editor.maskCanvas,
      crop.x,
      crop.y,
      crop.width,
      crop.height,
      0,
      0,
      crop.width,
      crop.height,
    );
    maskBlob = await canvasBlob(mask);
  }
  return { imageBlob: await canvasBlob(output), maskBlob, crop };
}

async function saveEditor(destination = "asset") {
  const editor = state.editor;
  if (!editor || editor.saving) return;
  editor.saving = true;
  const saveButtons = document.querySelectorAll(".orsw-editor__footer button");
  saveButtons.forEach((item) => {
    item.disabled = true;
  });
  try {
    const { imageBlob, maskBlob, crop } = await editorExportBlobs();
    const source = assetName(editor.asset).replace(
      /\s+edit(?:ed)?(?:\s+\d+)?$/i,
      "",
    );
    const created = await uploadAsset(imageBlob, {
      mask: maskBlob,
      name: `${source} — edit`,
      kind: "edit",
      metadata: {
        parent_asset_id: assetId(editor.asset),
        edit_operation:
          [...new Set(editor.operations)].join("+") || "composite",
        non_destructive: true,
        operations: [...new Set(editor.operations)],
        canvas: { width: editor.width, height: editor.height },
        export: { width: crop.width, height: crop.height },
        layers: editor.layers.map((layer) => ({
          name: layer.name,
          x: layer.x,
          y: layer.y,
          width: layer.width,
          height: layer.height,
          opacity: layer.opacity,
          visible: layer.visible,
        })),
      },
    });
    const useReference = destination === "reference";
    if (useReference && assetId(created)) {
      state.selectedAssets.add(assetId(created));
      syncReferenceRoleInstructions();
    }
    editor.saving = false;
    closeEditor();
    state.library = "assets";
    if (useReference) {
      state.tab = "create";
      setActionMessage(
        "Edited asset selected as a reference. Add a prompt and create when ready.",
        "success",
        false,
      );
    }
    if (destination === "canvas") {
      await openAssetOnCanvas(created);
      return;
    }
    renderHeader();
    renderMain();
    renderRail();
  } catch (error) {
    editor.saving = false;
    saveButtons.forEach((item) => {
      item.disabled = false;
    });
    toast(error?.message || "The edited asset could not be saved.", "error");
  }
}

function ensureLauncher() {
  injectStyles();
  if (document.getElementById(LAUNCHER_ID)) return;
  const launcher = dom(
    "button",
    {
      id: LAUNCHER_ID,
      type: "button",
      ariaLabel: "Open OpenRouter Studio workspace",
      onClick: () => void openWorkspace(launcher),
    },
    dom(
      "span",
      {},
      dom("span", { text: "Creative workspace" }),
      dom("strong", { text: "Open Studio" }),
    ),
  );
  document.body.append(launcher);
}

function handleGlobalShortcut(event) {
  if (!(event.altKey && event.shiftKey && event.key.toLowerCase() === "o"))
    return;
  const target = event.target;
  if (
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLSelectElement
  )
    return;
  event.preventDefault();
  if (state.open) closeWorkspace();
  else void openWorkspace(document.activeElement);
}

app.registerExtension({
  name: EXTENSION_NAME,

  setup() {
    ensureLauncher();
    window.addEventListener("keydown", handleGlobalShortcut);
  },

  getNodeMenuItems(node) {
    const nodeId = String(
      node?.comfyClass ?? node?.type ?? node?.constructor?.comfyClass ?? "",
    );
    if (!nodeId.startsWith("OpenRouterStudio")) return [];
    return [
      null,
      {
        content: "Open OpenRouter Studio",
        callback: () => void openWorkspace(),
      },
    ];
  },
});
