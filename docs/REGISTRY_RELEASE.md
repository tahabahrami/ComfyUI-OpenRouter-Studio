# Comfy Registry release checklist

OpenRouter Studio includes the package structure expected by current ComfyUI custom nodes: a PEP 621 `pyproject.toml`, `[tool.comfy]` metadata, an MIT license, a root README, a V3 `comfy_entrypoint`, declared dependencies, and a self-contained web directory. Its permanent Registry node ID is `openrouter-studio`, publisher ID is `tahabahrami`, and public source repository is `tahabahrami/ComfyUI-OpenRouter-Studio`.

## Before the first publication

1. Confirm the `tahabahrami` publisher is active and owns the publishing token.
2. Confirm the immutable `openrouter-studio` node ID before the first publication.
3. Verify the public source-repository and issue-tracker URLs under `[project.urls]`.
4. Confirm that the package name `openrouter-studio` and display name `OpenRouter Studio` are available and final.
5. Bump the project version and convert the matching Changelog section from `Unreleased` to a dated release.
6. Export and reopen sanitized status, image, and video example workflows.
7. Run the complete test suite using ComfyUI's Python environment.
8. Install the built/released artifact into a clean ComfyUI profile and verify all five nodes, Studio Mode, scoped queueing, asset upload/editor save, and the first-run connection wizard.
9. Run `python3 scripts/quick_setup.py --dry-run` on macOS/Linux or `py scripts\quick_setup.py --dry-run` on Windows, from both an already-installed `custom_nodes` checkout and a folder outside ComfyUI.
10. Confirm the release contains no API key, credential file, job ledger, catalogue cache, generated media, absolute local path, or personal workflow.

## Manager instructions after publication

After the Registry release is visible:

1. Open ComfyUI Manager and search for **OpenRouter Studio**.
2. Install the pack and restart ComfyUI.
3. The first-run connection screen opens automatically. Paste the key and select **Connect OpenRouter**. If the screen was dismissed, use **Add your API key** at the bottom-right of ComfyUI.

The Registry archive intentionally excludes `scripts/`; Manager users configure the key through the local first-run screen or **Add your API key** action. If browser setup is unavailable, download the latest GitHub release ZIP or clone the repository, then run the cross-platform fallback from that source folder:

```bash
python3 scripts/quick_setup.py
```

On Windows, use:

```powershell
py scripts\quick_setup.py
```

The fallback recognizes an existing Manager/custom_nodes installation and leaves its node files untouched; it runs the declared requirements through ComfyUI's Python and optionally configures the server-side credential. It is not shipped inside the lean Registry archive.

## Release verification command

Use the Python environment that launches the clean ComfyUI installation:

```bash
/path/to/comfy-python -m unittest discover -s tests -v
```

No live generation is required for Registry acceptance testing.
