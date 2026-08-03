"""ComfyUI V3 entrypoint for OpenRouter Studio."""

from __future__ import annotations

from importlib import import_module

from comfy_api.latest import ComfyExtension, io
from typing_extensions import override

from .openrouter_studio import __version__
from .openrouter_studio.routes import register_routes


WEB_DIRECTORY = "./web"

# Custom-node modules normally load after PromptServer initialization. Keeping
# this call tolerant also makes standalone imports and tooling predictable.
register_routes()


class OpenRouterStudioExtension(ComfyExtension):
    """Register catalogue-driven generation, recovery, asset, and status nodes."""

    @override
    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        node_module = import_module(".openrouter_studio.nodes", __package__)
        node_list = getattr(node_module, "NODE_LIST", None)
        if node_list is None:
            node_list = getattr(node_module, "NODE_CLASSES", None)
        if node_list is None:
            raise ImportError("OpenRouter Studio nodes.py must export NODE_LIST")
        return list(node_list)


async def comfy_entrypoint() -> OpenRouterStudioExtension:
    """Return the V3 extension instance expected by current ComfyUI."""

    register_routes()
    return OpenRouterStudioExtension()


__all__ = [
    "OpenRouterStudioExtension",
    "WEB_DIRECTORY",
    "__version__",
    "comfy_entrypoint",
]
