"""Built-in, frontend-neutral recipes for OpenRouter Studio.

The public contract is :func:`get_techniques`.  It returns a fresh, JSON-safe
list on every call so a browser request (or a caller that mutates its result)
can never change the built-in catalogue.

Recipe graphs deliberately use stable node ids and named sockets instead of
LiteGraph's transient numeric ids.  A frontend instantiator should:

* resolve ``model.mode == "auto"`` against the live OpenRouter catalogue and
  the listed ``requires``/``prefers`` capabilities;
* substitute ``{{inputs.<id>}}`` and ``{{settings.<id>}}`` tokens;
* create each concrete Comfy node from ``type`` and ``position``; and
* materialize the declared technique-input links onto the named node sockets.

This keeps the recipes portable while still mapping directly to the real
``OpenRouterStudioImage`` and ``OpenRouterStudioVideo`` node types.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

TECHNIQUE_SCHEMA_VERSION = 1

_ID_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
_NODE_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_MEDIA = frozenset({"image", "video", "mixed"})
_INPUT_TYPES = frozenset({"image", "images", "number", "select", "text", "video"})
_NODE_TYPES = frozenset({"OpenRouterStudioImage", "OpenRouterStudioVideo"})


def _input(
    input_id: str,
    label: str,
    input_type: str,
    help_text: str,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "id": input_id,
        "label": label,
        "type": input_type,
        "help": help_text,
        **extra,
    }


def _auto_model(media: str, requires: list[str], prefers: list[str]) -> dict[str, Any]:
    return {
        "mode": "auto",
        "media": media,
        "requires": requires,
        "prefers": prefers,
    }


def _node(
    node_id: str,
    node_type: str,
    title: str,
    position: list[int],
    *,
    requires: list[str],
    prefers: list[str],
    widgets: dict[str, Any],
) -> dict[str, Any]:
    media = "video" if node_type == "OpenRouterStudioVideo" else "image"
    return {
        "id": node_id,
        "type": node_type,
        "title": title,
        "position": position,
        "model": _auto_model(media, requires, prefers),
        "widgets": widgets,
    }


def _input_link(
    source: str, node: str, socket: str, *, mode: str = "connect"
) -> dict[str, Any]:
    return {
        "from": {"kind": "technique_input", "id": source},
        "to": {"node": node, "input": socket, "mode": mode},
    }


def _output(
    output_id: str,
    label: str,
    node: str,
    socket: str,
    media: str,
) -> dict[str, Any]:
    return {
        "id": output_id,
        "label": label,
        "node": node,
        "output": socket,
        "media": media,
    }


def _product_photo() -> dict[str, Any]:
    common = {
        "strict_validation": True,
        "save_raw_artifacts": True,
        "n": 1,
        "aspect_ratio": "{{settings.aspect_ratio}}",
        "quality": "{{settings.quality}}",
        "output_format": "png",
    }
    nodes = [
        _node(
            "hero",
            "OpenRouterStudioImage",
            "Hero product image",
            [420, 80],
            requires=["image-generation", "image-reference"],
            prefers=["high-quality", "prompt-adherence"],
            widgets={
                **common,
                "prompt": (
                    "Create a premium studio hero photograph of the exact referenced product. "
                    "Preserve its shape, materials, label, logo, colors, and proportions. "
                    "Use {{inputs.background}} with confident commercial lighting and realistic "
                    "contact shadows. Creative direction: {{inputs.direction}}. No extra products, "
                    "invented text, hands, or watermarks."
                ),
            },
        ),
        _node(
            "detail",
            "OpenRouterStudioImage",
            "Material detail",
            [420, 420],
            requires=["image-generation", "image-reference"],
            prefers=["high-quality", "reference-fidelity"],
            widgets={
                **common,
                "prompt": (
                    "Create an editorial close-up of the exact referenced product, emphasizing its "
                    "real materials, finish, craftsmanship, and one distinctive detail. Preserve all "
                    "branding and geometry. Background: {{inputs.background}}. Creative direction: "
                    "{{inputs.direction}}. Photorealistic, clean, no invented text or watermarks."
                ),
            },
        ),
        _node(
            "lifestyle",
            "OpenRouterStudioImage",
            "Lifestyle product image",
            [420, 760],
            requires=["image-generation", "image-reference"],
            prefers=["high-quality", "reference-fidelity"],
            widgets={
                **common,
                "prompt": (
                    "Place the exact referenced product in a tasteful, believable lifestyle scene. "
                    "The product remains the visual hero and must keep its real design, logo, label, "
                    "colors, and proportions. Background direction: {{inputs.background}}. Creative "
                    "direction: {{inputs.direction}}. Commercial photography, no watermarks."
                ),
            },
        ),
    ]
    links = [
        _input_link("product_reference", node["id"], "reference_images", mode="append")
        for node in nodes
    ]
    return {
        "id": "product-photo",
        "title": "Product Photo Suite",
        "description": (
            "Turn one clean product reference into a coordinated hero, material-detail, and "
            "lifestyle set without changing the product design."
        ),
        "media": "image",
        "category": "commerce",
        "badge": "3-shot set",
        "required_inputs": [
            _input(
                "product_reference",
                "Product reference",
                "image",
                "A clear image of the real product; transparent or plain backgrounds work best.",
                accept=["image/png", "image/jpeg", "image/webp"],
            )
        ],
        "optional_inputs": [
            _input(
                "direction",
                "Creative direction",
                "text",
                "Describe the campaign mood, lighting, and audience.",
                multiline=True,
            ),
            _input(
                "background",
                "Background",
                "select",
                "A reusable environment direction for all three shots.",
                options=[
                    "warm neutral studio",
                    "bright seamless white",
                    "dark cinematic studio",
                    "natural lifestyle",
                ],
            ),
        ],
        "defaults": {
            "inputs": {
                "direction": "Elegant, modern, tactile, and ready for a premium campaign.",
                "background": "warm neutral studio",
            },
            "settings": {"aspect_ratio": "1:1", "quality": "high"},
        },
        "capability_tags": [
            "image-generation",
            "image-reference",
            "reference-fidelity",
            "product-preservation",
            "multi-shot",
        ],
        "graph": {
            "version": 1,
            "nodes": nodes,
            "links": links,
            "outputs": [
                _output("hero_image", "Hero image", "hero", "images", "image"),
                _output("detail_image", "Detail image", "detail", "images", "image"),
                _output(
                    "lifestyle_image", "Lifestyle image", "lifestyle", "images", "image"
                ),
            ],
        },
    }


def _character_sheet() -> dict[str, Any]:
    return {
        "id": "character-sheet",
        "title": "Character Sheet",
        "description": (
            "Design a production-ready character sheet with consistent turnaround views, "
            "expressions, colors, and silhouette."
        ),
        "media": "image",
        "category": "characters",
        "badge": "Identity",
        "required_inputs": [
            _input(
                "character_brief",
                "Character brief",
                "text",
                "Describe age, appearance, wardrobe, personality, and non-negotiable traits.",
                multiline=True,
                placeholder="A warm, eccentric retired astronomer with…",
            )
        ],
        "optional_inputs": [
            _input(
                "character_reference",
                "Existing character reference",
                "image",
                "Optional artwork or photograph whose identity and design should be preserved.",
                accept=["image/png", "image/jpeg", "image/webp"],
            ),
            _input(
                "visual_style",
                "Visual style",
                "text",
                "The rendering medium and art direction.",
            ),
        ],
        "defaults": {
            "inputs": {
                "visual_style": "Polished animation pre-production art, clean shapes, readable details."
            },
            "settings": {"aspect_ratio": "4:3", "quality": "high"},
        },
        "capability_tags": [
            "image-generation",
            "optional-image-reference",
            "identity-consistency",
            "character-design",
            "layout",
        ],
        "graph": {
            "version": 1,
            "nodes": [
                _node(
                    "sheet",
                    "OpenRouterStudioImage",
                    "Character turnaround sheet",
                    [420, 180],
                    requires=["image-generation"],
                    prefers=["image-reference", "high-quality", "prompt-adherence"],
                    widgets={
                        "prompt": (
                            "Create one professional character design sheet for: "
                            "{{inputs.character_brief}}. Style: {{inputs.visual_style}}. Show the "
                            "same character in front, three-quarter, profile, and back views, plus "
                            "four clear facial expressions. Keep face, body proportions, wardrobe, "
                            "colors, and accessories identical in every view. Neutral light background, "
                            "orderly spacing, full figures visible, no cropped limbs, no watermark."
                        ),
                        "strict_validation": True,
                        "save_raw_artifacts": True,
                        "n": 1,
                        "aspect_ratio": "{{settings.aspect_ratio}}",
                        "quality": "{{settings.quality}}",
                        "output_format": "png",
                    },
                )
            ],
            "links": [
                _input_link(
                    "character_reference", "sheet", "reference_images", mode="append"
                )
            ],
            "outputs": [
                _output(
                    "character_sheet", "Character sheet", "sheet", "images", "image"
                )
            ],
        },
    }


def _image_to_video() -> dict[str, Any]:
    return {
        "id": "image-to-video",
        "title": "Animate an Image",
        "description": (
            "Turn a still into a controlled cinematic clip while treating the source as the "
            "opening frame, not a loose visual suggestion."
        ),
        "media": "video",
        "category": "motion",
        "badge": "I2V",
        "required_inputs": [
            _input(
                "source_image",
                "Starting image",
                "image",
                "The exact first frame of the generated clip.",
                accept=["image/png", "image/jpeg", "image/webp"],
            ),
            _input(
                "motion_direction",
                "Motion direction",
                "text",
                "Describe subject action, environmental motion, camera movement, and timing.",
                multiline=True,
                placeholder="She looks up slowly as the camera pushes in…",
            ),
        ],
        "optional_inputs": [
            _input(
                "constraints",
                "Keep stable",
                "text",
                "Details that must not change during the shot.",
                multiline=True,
            )
        ],
        "defaults": {
            "inputs": {
                "constraints": "Preserve identity, wardrobe, object geometry, scene layout, and lighting continuity."
            },
            "settings": {
                "duration": 5,
                "resolution": "720p",
                "aspect_ratio": "16:9",
                "generate_audio": "false",
            },
        },
        "capability_tags": [
            "video-generation",
            "image-to-video",
            "first-frame",
            "camera-motion",
            "silent-by-default",
        ],
        "graph": {
            "version": 1,
            "nodes": [
                _node(
                    "animate",
                    "OpenRouterStudioVideo",
                    "Animate first frame",
                    [420, 180],
                    requires=["video-generation", "first-frame"],
                    prefers=["image-to-video", "prompt-adherence"],
                    widgets={
                        "prompt": (
                            "Animate from the supplied first frame. Performance and motion: "
                            "{{inputs.motion_direction}}. Continuity constraints: {{inputs.constraints}}. "
                            "Use physically believable motion, coherent temporal detail, and a clean ending."
                        ),
                        "duration": "{{settings.duration}}",
                        "resolution": "{{settings.resolution}}",
                        "aspect_ratio": "{{settings.aspect_ratio}}",
                        "generate_audio": "{{settings.generate_audio}}",
                        "strict_validation": True,
                    },
                )
            ],
            "links": [_input_link("source_image", "animate", "first_frame")],
            "outputs": [
                _output("video", "Animated clip", "animate", "video", "video"),
                _output("poster", "Video poster", "animate", "poster", "image"),
            ],
        },
    }


def _first_last_frame() -> dict[str, Any]:
    return {
        "id": "first-last-frame-animation",
        "title": "First + Last Frame",
        "description": (
            "Generate a deliberate visual transition between two locked endpoint frames with "
            "clear performance and camera direction."
        ),
        "media": "video",
        "category": "motion",
        "badge": "Keyframes",
        "required_inputs": [
            _input(
                "first_frame",
                "First frame",
                "image",
                "The exact opening frame.",
                accept=["image/png", "image/jpeg", "image/webp"],
            ),
            _input(
                "last_frame",
                "Last frame",
                "image",
                "The exact target frame at the end of the clip.",
                accept=["image/png", "image/jpeg", "image/webp"],
            ),
            _input(
                "transition_direction",
                "Transition direction",
                "text",
                "Explain how the subject, environment, and camera move between the frames.",
                multiline=True,
            ),
        ],
        "optional_inputs": [
            _input(
                "constraints",
                "Continuity constraints",
                "text",
                "Identity or scene details that must remain stable.",
                multiline=True,
            )
        ],
        "defaults": {
            "inputs": {
                "constraints": "Keep identity, wardrobe, anatomy, object count, and environmental continuity stable."
            },
            "settings": {
                "duration": 5,
                "resolution": "720p",
                "aspect_ratio": "16:9",
                "generate_audio": "false",
            },
        },
        "capability_tags": [
            "video-generation",
            "first-frame",
            "last-frame",
            "transition",
            "silent-by-default",
        ],
        "graph": {
            "version": 1,
            "nodes": [
                _node(
                    "transition",
                    "OpenRouterStudioVideo",
                    "Animate between frames",
                    [420, 180],
                    requires=["video-generation", "first-frame", "last-frame"],
                    prefers=["prompt-adherence", "temporal-consistency"],
                    widgets={
                        "prompt": (
                            "Create one continuous shot from the supplied first frame to the supplied "
                            "last frame. Transition and performance: {{inputs.transition_direction}}. "
                            "Continuity constraints: {{inputs.constraints}}. Avoid cuts, dissolves, sudden "
                            "teleportation, duplicated subjects, or unrelated intermediate imagery."
                        ),
                        "duration": "{{settings.duration}}",
                        "resolution": "{{settings.resolution}}",
                        "aspect_ratio": "{{settings.aspect_ratio}}",
                        "generate_audio": "{{settings.generate_audio}}",
                        "strict_validation": True,
                    },
                )
            ],
            "links": [
                _input_link("first_frame", "transition", "first_frame"),
                _input_link("last_frame", "transition", "last_frame"),
            ],
            "outputs": [
                _output("video", "Transition clip", "transition", "video", "video"),
                _output("poster", "Video poster", "transition", "poster", "image"),
            ],
        },
    }


_STORYBOARD_BEATS = (
    (
        "establishing",
        "Establishing frame",
        "Establish the location, time, scale, and subject relationship.",
    ),
    (
        "setup",
        "Setup frame",
        "Clarify the protagonist's immediate goal and screen direction.",
    ),
    (
        "action",
        "Action frame",
        "Show the decisive action in a strong, readable silhouette.",
    ),
    (
        "escalation",
        "Escalation frame",
        "Raise the visual stakes while preserving spatial continuity.",
    ),
    (
        "climax",
        "Climax frame",
        "Capture the emotional and visual peak of the sequence.",
    ),
    (
        "resolution",
        "Resolution frame",
        "Land on a clear final image that resolves the beat.",
    ),
)


def _storyboard_frames() -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    for index, (node_id, title, beat) in enumerate(_STORYBOARD_BEATS):
        row, column = divmod(index, 3)
        nodes.append(
            _node(
                node_id,
                "OpenRouterStudioImage",
                title,
                [420 + column * 430, 100 + row * 420],
                requires=["image-generation"],
                prefers=["image-reference", "prompt-adherence", "fast"],
                widgets={
                    "prompt": (
                        f"Storyboard frame {index + 1} of 6. {beat} Story: "
                        "{{inputs.story_brief}}. Visual direction: {{inputs.visual_style}}. "
                        "Preserve the same characters, wardrobe, props, environment, palette, and "
                        "screen direction across the sequence. One cinematic composition, no panel "
                        "grid, no captions, no watermark."
                    ),
                    "strict_validation": True,
                    "save_raw_artifacts": True,
                    "n": 1,
                    "aspect_ratio": "{{settings.aspect_ratio}}",
                    "quality": "{{settings.quality}}",
                    "output_format": "png",
                },
            )
        )
        links.append(
            _input_link("look_reference", node_id, "reference_images", mode="append")
        )
        outputs.append(_output(f"frame_{index + 1}", title, node_id, "images", "image"))
    return {
        "id": "storyboard-frames",
        "title": "Six-Beat Storyboard",
        "description": (
            "Expand a story beat into six individually usable cinematic frames arranged as an "
            "editable Comfy subgraph."
        ),
        "media": "image",
        "category": "storytelling",
        "badge": "6 frames",
        "required_inputs": [
            _input(
                "story_brief",
                "Story beat",
                "text",
                "Describe the characters, location, action, emotional turn, and ending.",
                multiline=True,
            )
        ],
        "optional_inputs": [
            _input(
                "look_reference",
                "Look reference",
                "image",
                "Optional character, location, or style reference shared by every frame.",
                accept=["image/png", "image/jpeg", "image/webp"],
            ),
            _input(
                "visual_style",
                "Visual direction",
                "text",
                "Rendering style, palette, lens language, and atmosphere.",
                multiline=True,
            ),
        ],
        "defaults": {
            "inputs": {
                "visual_style": "Cohesive cinematic storyboard art, expressive staging, consistent color script."
            },
            "settings": {"aspect_ratio": "16:9", "quality": "high"},
        },
        "capability_tags": [
            "image-generation",
            "optional-image-reference",
            "storyboard",
            "multi-shot",
            "editable-subgraph",
        ],
        "graph": {"version": 1, "nodes": nodes, "links": links, "outputs": outputs},
    }


def _social_variants() -> dict[str, Any]:
    variants = (
        ("square", "Square post", "1:1", "center-weighted social feed composition"),
        (
            "portrait",
            "Vertical story",
            "9:16",
            "mobile-first vertical composition with safe top and bottom zones",
        ),
        (
            "landscape",
            "Landscape post",
            "16:9",
            "wide cinematic composition with a clear focal point",
        ),
    )
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    for index, (node_id, title, ratio, composition) in enumerate(variants):
        nodes.append(
            _node(
                node_id,
                "OpenRouterStudioImage",
                title,
                [420, 80 + index * 360],
                requires=["image-generation", "image-reference", "aspect-ratio"],
                prefers=["image-editing", "reference-fidelity", "high-quality"],
                widgets={
                    "prompt": (
                        "Adapt the referenced campaign image into a "
                        f"{composition}. Campaign message: "
                        "{{inputs.campaign_message}}. Preserve the main subject, identity, product "
                        "design, brand colors, and intended visual style. Extend or recompose the "
                        "environment naturally; do not stretch, crop through faces, invent logos, "
                        "or render new text."
                    ),
                    "strict_validation": True,
                    "save_raw_artifacts": True,
                    "n": 1,
                    "aspect_ratio": ratio,
                    "quality": "{{settings.quality}}",
                    "output_format": "png",
                },
            )
        )
        links.append(
            _input_link("source_image", node_id, "reference_images", mode="append")
        )
        outputs.append(_output(node_id, title, node_id, "images", "image"))
    return {
        "id": "social-variants",
        "title": "Social Format Variants",
        "description": (
            "Recompose one approved visual for square, vertical, and landscape placements while "
            "preserving its subject and campaign identity."
        ),
        "media": "image",
        "category": "social",
        "badge": "3 formats",
        "required_inputs": [
            _input(
                "source_image",
                "Approved campaign image",
                "image",
                "The source visual to adapt across formats.",
                accept=["image/png", "image/jpeg", "image/webp"],
            )
        ],
        "optional_inputs": [
            _input(
                "campaign_message",
                "Campaign message",
                "text",
                "Describes the intended idea and hierarchy; text itself is not rendered.",
                multiline=True,
            )
        ],
        "defaults": {
            "inputs": {
                "campaign_message": "Keep the original campaign idea clear, premium, and immediately readable."
            },
            "settings": {"quality": "high"},
        },
        "capability_tags": [
            "image-generation",
            "image-reference",
            "image-editing",
            "aspect-ratio",
            "campaign-variants",
        ],
        "graph": {"version": 1, "nodes": nodes, "links": links, "outputs": outputs},
    }


def _validate_input_descriptor(value: Any, *, context: str) -> None:
    if not isinstance(value, dict):
        raise ValueError(f"{context} must be an object")
    for key in ("id", "label", "type", "help"):
        if not isinstance(value.get(key), str) or not value[key].strip():
            raise ValueError(f"{context}.{key} must be a non-empty string")
    if not _NODE_ID_PATTERN.fullmatch(value["id"]):
        raise ValueError(f"{context}.id must be a stable snake_case id")
    if value["type"] not in _INPUT_TYPES:
        raise ValueError(f"{context}.type is unsupported: {value['type']!r}")
    if value["type"] == "select":
        options = value.get("options")
        if (
            not isinstance(options, list)
            or not options
            or not all(isinstance(v, str) for v in options)
        ):
            raise ValueError(f"{context}.options must be a non-empty string list")


def validate_techniques(techniques: Any) -> None:
    """Validate a candidate technique list, raising ``ValueError`` on drift.

    The function is public primarily for route/tests and for validating future
    third-party recipe packs before merging them into the browser catalogue.
    """

    if not isinstance(techniques, (list, tuple)) or not techniques:
        raise ValueError("techniques must be a non-empty list")

    technique_ids: set[str] = set()
    required_top_level = {
        "id",
        "title",
        "description",
        "media",
        "category",
        "badge",
        "required_inputs",
        "optional_inputs",
        "defaults",
        "capability_tags",
        "graph",
    }

    for index, technique in enumerate(techniques):
        context = f"techniques[{index}]"
        if not isinstance(technique, dict):
            raise ValueError(f"{context} must be an object")
        missing = sorted(required_top_level.difference(technique))
        if missing:
            raise ValueError(f"{context} is missing fields: {', '.join(missing)}")

        technique_id = technique.get("id")
        if not isinstance(technique_id, str) or not _ID_PATTERN.fullmatch(technique_id):
            raise ValueError(f"{context}.id must be a stable kebab-case id")
        if technique_id in technique_ids:
            raise ValueError(f"duplicate technique id: {technique_id}")
        technique_ids.add(technique_id)

        for key in ("title", "description", "category", "badge"):
            if not isinstance(technique.get(key), str) or not technique[key].strip():
                raise ValueError(f"{context}.{key} must be a non-empty string")
        if technique.get("media") not in _MEDIA:
            raise ValueError(f"{context}.media must be one of {sorted(_MEDIA)}")

        required_inputs = technique.get("required_inputs")
        optional_inputs = technique.get("optional_inputs")
        if not isinstance(required_inputs, list) or not required_inputs:
            raise ValueError(f"{context}.required_inputs must be a non-empty list")
        if not isinstance(optional_inputs, list):
            raise ValueError(f"{context}.optional_inputs must be a list")
        for input_index, descriptor in enumerate([*required_inputs, *optional_inputs]):
            _validate_input_descriptor(
                descriptor, context=f"{context}.inputs[{input_index}]"
            )
        input_ids = [value["id"] for value in [*required_inputs, *optional_inputs]]
        if len(input_ids) != len(set(input_ids)):
            raise ValueError(f"{context} contains duplicate input ids")
        input_id_set = set(input_ids)

        defaults = technique.get("defaults")
        if not isinstance(defaults, dict):
            raise ValueError(f"{context}.defaults must be an object")
        if set(defaults) != {"inputs", "settings"}:
            raise ValueError(
                f"{context}.defaults must contain only inputs and settings"
            )
        if not isinstance(defaults["inputs"], dict) or not isinstance(
            defaults["settings"], dict
        ):
            raise ValueError(f"{context}.defaults inputs/settings must be objects")
        unknown_default_inputs = set(defaults["inputs"]).difference(input_id_set)
        if unknown_default_inputs:
            raise ValueError(
                f"{context} has defaults for unknown inputs: {sorted(unknown_default_inputs)}"
            )

        tags = technique.get("capability_tags")
        if (
            not isinstance(tags, list)
            or not tags
            or not all(
                isinstance(tag, str) and _ID_PATTERN.fullmatch(tag) for tag in tags
            )
        ):
            raise ValueError(
                f"{context}.capability_tags must be non-empty kebab-case strings"
            )
        if len(tags) != len(set(tags)):
            raise ValueError(f"{context}.capability_tags must be unique")

        graph = technique.get("graph")
        if not isinstance(graph, dict) or set(graph) != {
            "version",
            "nodes",
            "links",
            "outputs",
        }:
            raise ValueError(
                f"{context}.graph must contain version, nodes, links, and outputs"
            )
        if graph["version"] != 1:
            raise ValueError(f"{context}.graph.version must be 1")
        if not isinstance(graph["nodes"], list) or not graph["nodes"]:
            raise ValueError(f"{context}.graph.nodes must be a non-empty list")
        if not isinstance(graph["links"], list) or not isinstance(
            graph["outputs"], list
        ):
            raise ValueError(f"{context}.graph links/outputs must be lists")
        if not graph["outputs"]:
            raise ValueError(f"{context}.graph.outputs must be non-empty")

        node_ids: set[str] = set()
        for node_index, node in enumerate(graph["nodes"]):
            node_context = f"{context}.graph.nodes[{node_index}]"
            if not isinstance(node, dict):
                raise ValueError(f"{node_context} must be an object")
            if set(node) != {"id", "type", "title", "position", "model", "widgets"}:
                raise ValueError(f"{node_context} has an invalid node shape")
            node_id = node.get("id")
            if not isinstance(node_id, str) or not _NODE_ID_PATTERN.fullmatch(node_id):
                raise ValueError(f"{node_context}.id must be snake_case")
            if node_id in node_ids:
                raise ValueError(f"{context} has duplicate node id {node_id!r}")
            node_ids.add(node_id)
            if node.get("type") not in _NODE_TYPES:
                raise ValueError(f"{node_context}.type is unsupported")
            if not isinstance(node.get("title"), str) or not node["title"].strip():
                raise ValueError(f"{node_context}.title must be non-empty")
            position = node.get("position")
            if (
                not isinstance(position, list)
                or len(position) != 2
                or not all(isinstance(value, int) for value in position)
            ):
                raise ValueError(f"{node_context}.position must contain two integers")
            model = node.get("model")
            if not isinstance(model, dict) or set(model) != {
                "mode",
                "media",
                "requires",
                "prefers",
            }:
                raise ValueError(f"{node_context}.model has an invalid shape")
            if model["mode"] != "auto" or model["media"] not in {"image", "video"}:
                raise ValueError(
                    f"{node_context}.model must declare an image/video auto selector"
                )
            if not isinstance(model["requires"], list) or not isinstance(
                model["prefers"], list
            ):
                raise ValueError(f"{node_context}.model capabilities must be lists")
            if not isinstance(node.get("widgets"), dict) or not node["widgets"]:
                raise ValueError(f"{node_context}.widgets must be a non-empty object")

        for link_index, link in enumerate(graph["links"]):
            link_context = f"{context}.graph.links[{link_index}]"
            if not isinstance(link, dict) or set(link) != {"from", "to"}:
                raise ValueError(f"{link_context} has an invalid link shape")
            source, target = link["from"], link["to"]
            if not isinstance(source, dict) or source.get("kind") != "technique_input":
                raise ValueError(
                    f"{link_context}.from must reference a technique input"
                )
            if source.get("id") not in input_id_set:
                raise ValueError(
                    f"{link_context} references unknown input {source.get('id')!r}"
                )
            if not isinstance(target, dict) or target.get("node") not in node_ids:
                raise ValueError(f"{link_context} references an unknown target node")
            if not isinstance(target.get("input"), str) or not target["input"]:
                raise ValueError(f"{link_context}.to.input must be non-empty")
            if target.get("mode") not in {"connect", "append"}:
                raise ValueError(f"{link_context}.to.mode must be connect or append")

        output_ids: set[str] = set()
        for output_index, output in enumerate(graph["outputs"]):
            output_context = f"{context}.graph.outputs[{output_index}]"
            if not isinstance(output, dict) or set(output) != {
                "id",
                "label",
                "node",
                "output",
                "media",
            }:
                raise ValueError(f"{output_context} has an invalid output shape")
            output_id = output.get("id")
            if not isinstance(output_id, str) or not _NODE_ID_PATTERN.fullmatch(
                output_id
            ):
                raise ValueError(f"{output_context}.id must be snake_case")
            if output_id in output_ids:
                raise ValueError(f"{context} has duplicate output id {output_id!r}")
            output_ids.add(output_id)
            if output.get("node") not in node_ids:
                raise ValueError(f"{output_context} references unknown node")
            if output.get("media") not in {"image", "video"}:
                raise ValueError(f"{output_context}.media must be image or video")
            for key in ("label", "output"):
                if not isinstance(output.get(key), str) or not output[key].strip():
                    raise ValueError(f"{output_context}.{key} must be non-empty")

    # This is the same operation used by aiohttp's JSON response encoder.  Run
    # it here so a future accidental Path/set/bytes value fails at import/tests,
    # never inside a user's browser request.
    try:
        json.dumps(techniques, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"techniques are not JSON-safe: {exc}") from exc


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


_RAW_TECHNIQUES = [
    _product_photo(),
    _character_sheet(),
    _image_to_video(),
    _first_last_frame(),
    _storyboard_frames(),
    _social_variants(),
]
validate_techniques(_RAW_TECHNIQUES)
_BUILT_IN_TECHNIQUES = _freeze(_RAW_TECHNIQUES)
del _RAW_TECHNIQUES


def get_techniques() -> list[dict[str, Any]]:
    """Return the six immutable built-in techniques as a fresh JSON-safe list."""

    result = _thaw(_BUILT_IN_TECHNIQUES)
    # Narrowing assertion for readers/type checkers; validation already ran at
    # module import and the frozen source cannot subsequently drift.
    assert isinstance(result, list)
    return result


__all__ = ["TECHNIQUE_SCHEMA_VERSION", "get_techniques", "validate_techniques"]
