#!/usr/bin/env python3
"""Safe cross-platform installer and setup wizard for OpenRouter Studio.

The wizard intentionally has no third-party imports. It can be launched with a
regular Python, discovers the Python bundled with ComfyUI, installs this pack
without replacing an existing directory, installs requirements with ComfyUI's
Python, and delegates credential storage to openrouter_studio.config.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import os
import platform
import re
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Iterator, Mapping, Optional, Sequence, TextIO, Union


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACK_DIRECTORY_NAME = "ComfyUI-OpenRouter-Studio"
USER_MARKER = "OPENROUTER_STUDIO_USER_DIRECTORY="


class SetupError(RuntimeError):
    """A setup problem that can be explained without a traceback."""


@dataclass(frozen=True)
class SetupPaths:
    comfy_root: Path
    comfy_python: Path
    user_directory: Path
    installed_project: Path


class Reporter:
    """Small plain-text reporter that is easy to read and easy to test."""

    def __init__(self, output: TextIO = sys.stdout, error: TextIO = sys.stderr):
        self.output = output
        self.error = error

    def heading(self, message: str) -> None:
        print(f"\n== {message} ==", file=self.output)

    def info(self, message: str) -> None:
        print(f"  {message}", file=self.output)

    def ok(self, message: str) -> None:
        print(f"  OK: {message}", file=self.output)

    def warning(self, message: str) -> None:
        print(f"  Note: {message}", file=self.output)

    def fail(self, message: str) -> None:
        print(f"Setup stopped: {message}", file=self.error)


def _same_path(left: Path, right: Path) -> bool:
    try:
        return left.samefile(right)
    except (FileNotFoundError, OSError):
        return os.path.normcase(str(left.resolve(strict=False))) == os.path.normcase(
            str(right.resolve(strict=False))
        )


def _inside(child: Path, parent: Path) -> bool:
    child_text = os.path.normcase(str(child.resolve(strict=False)))
    parent_text = os.path.normcase(str(parent.resolve(strict=False)))
    try:
        return os.path.commonpath([child_text, parent_text]) == parent_text
    except ValueError:
        return False


def is_comfy_root(path: Path) -> bool:
    """Return whether a path looks like the actual ComfyUI source directory."""

    return path.is_dir() and (path / "main.py").is_file() and (path / "custom_nodes").is_dir()


def normalize_comfy_root(path: Path) -> Optional[Path]:
    """Accept either ComfyUI itself or a portable/Desktop parent containing it."""

    candidate = path.expanduser().resolve(strict=False)
    if is_comfy_root(candidate):
        return candidate
    nested = candidate / "ComfyUI"
    if is_comfy_root(nested):
        return nested.resolve(strict=False)
    return None


def is_openrouter_studio(path: Path) -> bool:
    return (
        path.is_dir()
        and (path / "__init__.py").is_file()
        and (path / "requirements.txt").is_file()
        and (path / "openrouter_studio" / "config.py").is_file()
    )


def _add_candidate(result: list[Path], value: Path) -> None:
    normalized = normalize_comfy_root(value)
    if normalized is None or any(_same_path(normalized, item) for item in result):
        return
    result.append(normalized)


def common_comfy_candidates(
    *,
    home: Optional[Path] = None,
    environment: Optional[Mapping[str, str]] = None,
    system: Optional[str] = None,
) -> list[Path]:
    """Return bounded, conventional locations without scanning an entire disk."""

    home = (home or Path.home()).expanduser()
    environment = environment or os.environ
    system = (system or platform.system()).lower()
    candidates: list[Path] = []

    for variable in ("COMFYUI_PATH", "COMFYUI_ROOT", "COMFYUI_DIR"):
        raw = environment.get(variable, "").strip()
        if raw:
            candidates.append(Path(raw).expanduser())

    candidates.extend(
        [
            home / "ComfyUI",
            home / "comfyui",
            home / "Documents" / "ComfyUI",
            home / "Desktop" / "ComfyUI",
            home / "Downloads" / "ComfyUI",
            home / "ComfyUI_windows_portable",
            home / "Downloads" / "ComfyUI_windows_portable",
        ]
    )

    if system == "darwin":
        candidates.extend(
            [
                home / "Applications" / "ComfyUI",
                home / "Library" / "Application Support" / "ComfyUI",
            ]
        )
    elif system == "windows":
        for variable in ("LOCALAPPDATA", "APPDATA"):
            raw = environment.get(variable, "").strip()
            if raw:
                base = Path(raw)
                candidates.extend(
                    [
                        base / "ComfyUI",
                        base / "Programs" / "ComfyUI",
                        base / "Programs" / "ComfyUI" / "resources",
                    ]
                )
    else:
        candidates.extend([home / ".local" / "share" / "ComfyUI", Path("/opt/ComfyUI")])

    # ComfyUI Desktop commonly creates one bounded install layer here.
    install_roots = [home / "ComfyUI-Installs", home / "Documents" / "ComfyUI-Installs"]
    for install_root in install_roots:
        if install_root.is_dir():
            candidates.extend(sorted(install_root.glob("*/ComfyUI")))

    return candidates


def discover_comfy_roots(
    *,
    source: Path = PROJECT_ROOT,
    current_directory: Optional[Path] = None,
    common_candidates: Optional[Iterable[Path]] = None,
) -> list[Path]:
    roots: list[Path] = []
    source = source.resolve(strict=False)
    current_directory = (current_directory or Path.cwd()).resolve(strict=False)

    # If the script already lives in custom_nodes, this is the strongest signal.
    for path in (source, current_directory):
        for ancestor in (path, *path.parents):
            if ancestor.name.lower() == "custom_nodes":
                _add_candidate(roots, ancestor.parent)
                break

    for path in (Path(sys.executable), current_directory):
        for ancestor in (path, *path.parents):
            _add_candidate(roots, ancestor)

    discovery_candidates = (
        common_comfy_candidates() if common_candidates is None else common_candidates
    )
    for candidate in discovery_candidates:
        _add_candidate(roots, candidate)
    return roots


def select_comfy_root(
    candidates: Sequence[Path],
    *,
    requested: Optional[Path],
    assume_yes: bool,
    input_fn: Callable[[str], str] = input,
) -> Path:
    if requested is not None:
        root = normalize_comfy_root(requested)
        if root is None:
            raise SetupError(
                f"{requested} is not a ComfyUI folder. Choose the folder containing "
                "main.py and custom_nodes."
            )
        return root
    if not candidates:
        if not sys.stdin.isatty():
            raise SetupError("ComfyUI was not found. Re-run with --comfy-root PATH.")
        raw = input_fn("ComfyUI was not found automatically. Paste its folder path: ").strip()
        root = normalize_comfy_root(Path(raw)) if raw else None
        if root is None:
            raise SetupError("That folder does not contain main.py and custom_nodes.")
        return root
    if len(candidates) == 1 or assume_yes:
        return candidates[0]

    print("More than one ComfyUI installation was found:")
    for index, path in enumerate(candidates, start=1):
        print(f"  {index}. {path}")
    raw = input_fn(f"Use which installation? [1-{len(candidates)}, default 1] ").strip()
    if not raw:
        return candidates[0]
    try:
        selected = int(raw)
    except ValueError as exc:
        raise SetupError("Enter the number beside the ComfyUI installation.") from exc
    if selected < 1 or selected > len(candidates):
        raise SetupError("The selected ComfyUI number is outside the displayed list.")
    return candidates[selected - 1]


def _python_paths(comfy_root: Path) -> list[Path]:
    parent = comfy_root.parent
    if os.name == "nt":
        return [
            comfy_root / ".venv" / "Scripts" / "python.exe",
            comfy_root / "venv" / "Scripts" / "python.exe",
            parent / "python_embeded" / "python.exe",
            parent / "python_embedded" / "python.exe",
            parent / "standalone-env" / "Scripts" / "python.exe",
        ]
    return [
        comfy_root / ".venv" / "bin" / "python",
        comfy_root / "venv" / "bin" / "python",
        parent / "standalone-env" / "bin" / "python",
        parent / "python_embeded" / "bin" / "python",
        parent / "python_embedded" / "bin" / "python",
    ]


def _resolve_executable(value: Union[str, Path]) -> Optional[Path]:
    raw = str(value)
    expanded = Path(raw).expanduser()
    if expanded.is_file():
        # Keep a virtual-environment launcher path intact. Resolving its symlink
        # can silently switch Python back to the base interpreter and install
        # dependencies outside the environment that actually runs ComfyUI.
        return expanded.absolute()
    located = shutil.which(raw)
    return Path(located).absolute() if located else None


def find_comfy_python(
    comfy_root: Path,
    *,
    requested: Optional[Union[str, Path]] = None,
    current_python: Optional[Path] = None,
) -> Path:
    if requested is not None:
        resolved = _resolve_executable(requested)
        if resolved is None:
            raise SetupError(f"The requested Python executable was not found: {requested}")
        return resolved

    candidates = _python_paths(comfy_root)
    current = (current_python or Path(sys.executable)).absolute()
    if _inside(current, comfy_root.parent):
        candidates.append(current)
    for candidate in candidates:
        if candidate.is_file():
            # Do not resolve venv/bin/python symlinks; their path determines
            # which site-packages Python loads.
            return candidate.absolute()
    raise SetupError(
        "ComfyUI's Python was not found. Re-run with --python pointing to the Python "
        "executable used to launch ComfyUI."
    )


def verify_python(
    python: Path,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    try:
        result = runner(
            [str(python), "--version"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SetupError(f"Could not start ComfyUI's Python: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "unknown error").strip()
        raise SetupError(f"ComfyUI's Python could not run: {detail}")
    version = (result.stdout or result.stderr or "Python").strip()
    match = re.search(r"Python\s+(\d+)\.(\d+)", version)
    if match is None:
        raise SetupError(f"Could not determine the selected Python version: {version}")
    if (int(match.group(1)), int(match.group(2))) < (3, 11):
        raise SetupError(
            f"OpenRouter Studio requires Python 3.11 or newer, but ComfyUI uses {version}."
        )
    return version


def discover_user_directory(
    comfy_root: Path,
    comfy_python: Path,
    *,
    requested: Optional[Path] = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> tuple[Path, bool]:
    """Return (path, was_probed_from_ComfyUI)."""

    if requested is not None:
        return requested.expanduser().resolve(strict=False), True
    code = (
        "import pathlib, folder_paths; "
        f"print({USER_MARKER!r} + str(pathlib.Path(folder_paths.get_user_directory()).resolve()))"
    )
    try:
        result = runner(
            [str(comfy_python), "-c", code],
            cwd=str(comfy_root),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        result = None
    if result is not None and result.returncode == 0:
        for line in result.stdout.splitlines():
            if line.startswith(USER_MARKER):
                raw = line[len(USER_MARKER) :].strip()
                if raw:
                    return Path(raw).expanduser().resolve(strict=False), True
    return (comfy_root / "user").resolve(strict=False), False


def locate_existing_install(comfy_root: Path, source: Path) -> Optional[Path]:
    custom_nodes = comfy_root / "custom_nodes"
    if _inside(source, custom_nodes) and is_openrouter_studio(source):
        return source.resolve(strict=False)
    preferred = custom_nodes / PACK_DIRECTORY_NAME
    if preferred.exists():
        if is_openrouter_studio(preferred):
            return preferred.absolute()
        raise SetupError(
            f"{preferred} already exists but is not OpenRouter Studio. Nothing was replaced. "
            "Move or rename that folder yourself, then run setup again."
        )
    matches = [item for item in custom_nodes.iterdir() if is_openrouter_studio(item)]
    if len(matches) == 1:
        return matches[0].absolute()
    if len(matches) > 1:
        raise SetupError(
            "More than one OpenRouter Studio installation was found in custom_nodes. "
            "Keep the intended copy and remove the duplicates manually."
        )
    return None


def _copy_ignore(directory: str, names: list[str]) -> set[str]:
    ignored = {
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "build",
        "dist",
        "output",
        "temp",
        "generated",
        "artifacts",
        ".DS_Store",
        "credentials.json",
        "catalog_cache.json",
    }
    root = Path(directory)
    return {
        name
        for name in names
        if name in ignored
        or name.startswith(".env")
        or name.startswith("credentials.json.")
        or name.endswith(".egg-info")
        or name.endswith((".pyc", ".pyo"))
        or name.endswith((".sqlite", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm", ".log"))
        or (root / name).is_symlink()
    }


def install_project(
    source: Path,
    comfy_root: Path,
    *,
    method: str = "auto",
    dry_run: bool = False,
) -> tuple[Path, str]:
    source = source.resolve(strict=False)
    if not is_openrouter_studio(source):
        raise SetupError(f"The setup source is incomplete: {source}")
    existing = locate_existing_install(comfy_root, source)
    if existing is not None:
        return existing, "already installed"

    custom_nodes = comfy_root / "custom_nodes"
    destination = custom_nodes / PACK_DIRECTORY_NAME
    if _inside(destination, source):
        raise SetupError(
            "The selected ComfyUI is inside this download, so copying would recurse into "
            "itself. Move the download elsewhere or use --install-method symlink."
        )
    if destination.exists() or destination.is_symlink():
        raise SetupError(f"Nothing was replaced because {destination} already exists.")
    selected_method = method
    if selected_method == "auto":
        selected_method = "copy"
    if selected_method not in {"copy", "symlink"}:
        raise SetupError("Install method must be auto, copy, or symlink.")
    if dry_run:
        return destination, f"would {selected_method}"

    if selected_method == "symlink":
        try:
            destination.symlink_to(source, target_is_directory=True)
        except OSError as exc:
            raise SetupError(
                f"Could not create the requested symlink: {exc}. Try --install-method copy."
            ) from exc
        return destination, "linked"

    staging = custom_nodes / f".{PACK_DIRECTORY_NAME}.install-{uuid.uuid4().hex}.tmp"
    try:
        shutil.copytree(source, staging, symlinks=False, ignore=_copy_ignore)
        os.replace(staging, destination)
    except Exception as exc:
        if staging.exists() and _inside(staging, custom_nodes) and staging.name.startswith(
            f".{PACK_DIRECTORY_NAME}.install-"
        ):
            shutil.rmtree(staging, ignore_errors=True)
        raise SetupError(f"Could not copy OpenRouter Studio into custom_nodes: {exc}") from exc
    return destination, "copied"


def install_requirements(
    comfy_python: Path,
    project: Path,
    *,
    dry_run: bool,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> list[str]:
    requirements = project / "requirements.txt"
    if not requirements.is_file():
        raise SetupError(f"requirements.txt is missing from {project}")
    command = [
        str(comfy_python),
        "-m",
        "pip",
        "--disable-pip-version-check",
        "install",
        "--requirement",
        str(requirements),
    ]
    if dry_run:
        return command
    child_environment = dict(os.environ)
    # Dependency installation does not need secrets or the private data override.
    child_environment.pop("OPENROUTER_API_KEY", None)
    child_environment.pop("OPENROUTER_STUDIO_DATA_DIR", None)
    try:
        result = runner(command, env=child_environment, check=False)
    except OSError as exc:
        raise SetupError(f"Could not start pip with ComfyUI's Python: {exc}") from exc
    if result.returncode != 0:
        raise SetupError(
            "Dependency installation failed. The pip details above usually identify the "
            "package or network problem. No existing node files were replaced."
        )
    return command


@contextlib.contextmanager
def _data_directory_environment(user_directory: Path) -> Iterator[Path]:
    data_directory = user_directory / "__openrouter_studio"
    previous = os.environ.get("OPENROUTER_STUDIO_DATA_DIR")
    os.environ["OPENROUTER_STUDIO_DATA_DIR"] = str(data_directory)
    try:
        yield data_directory
    finally:
        if previous is None:
            os.environ.pop("OPENROUTER_STUDIO_DATA_DIR", None)
        else:
            os.environ["OPENROUTER_STUDIO_DATA_DIR"] = previous


def configure_credential(
    user_directory: Path,
    *,
    shared_key_file: Optional[Path] = None,
    replace: bool = False,
    assume_yes: bool = False,
    dry_run: bool = False,
    input_fn: Callable[[str], str] = input,
    getpass_fn: Callable[[str], str] = getpass.getpass,
) -> tuple[bool, str]:
    """Configure a credential without ever accepting it as a command-line value."""

    sys.path.insert(0, str(PROJECT_ROOT))
    try:
        from openrouter_studio.config import (
            ConfigurationError,
            key_status,
            link_api_key_file,
            store_api_key,
        )
    finally:
        try:
            sys.path.remove(str(PROJECT_ROOT))
        except ValueError:
            pass

    if dry_run:
        return False, "dry run: credential was not changed"
    with _data_directory_environment(user_directory) as data_directory:
        status = key_status()
        environment_managed = status.get("source") == "OPENROUTER_API_KEY environment variable"
        if environment_managed:
            return False, "key already configured via OPENROUTER_API_KEY environment variable"
        if shared_key_file is not None:
            try:
                link_api_key_file(shared_key_file.expanduser().resolve(strict=False))
            except ConfigurationError as exc:
                raise SetupError(str(exc)) from exc
            return True, f"secure shared-key reference saved in {data_directory}"

        if status.get("configured") and not replace:
            source = str(status.get("source") or "secure configuration")
            return False, f"key already configured via {source}"

        if not assume_yes:
            try:
                answer = input_fn("Configure your OpenRouter API key now? [Y/n] ").strip().lower()
            except EOFError:
                return False, "key setup skipped; re-run interactively to configure it"
            if answer not in {"", "y", "yes"}:
                return False, "key setup skipped"
        try:
            key = getpass_fn("Paste your OpenRouter API key (hidden): ")
        except (EOFError, KeyboardInterrupt) as exc:
            raise SetupError(
                "Hidden key input was cancelled. Re-run this wizard or scripts/configure.py later."
            ) from exc
        try:
            store_api_key(key)
        except ConfigurationError as exc:
            raise SetupError(str(exc)) from exc
        return True, f"key stored securely in {data_directory}"


def _arguments(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Find ComfyUI, install OpenRouter Studio safely, install dependencies with "
            "ComfyUI's Python, and configure a private OpenRouter key."
        )
    )
    parser.add_argument(
        "--comfy-root",
        type=Path,
        help="ComfyUI folder containing main.py and custom_nodes (auto-detected by default).",
    )
    parser.add_argument(
        "--python",
        dest="comfy_python",
        help="Python executable used by ComfyUI (auto-detected by default).",
    )
    parser.add_argument(
        "--user-dir",
        type=Path,
        help="Active ComfyUI user directory (probed from ComfyUI by default).",
    )
    parser.add_argument(
        "--install-method",
        choices=("auto", "copy", "symlink"),
        default="auto",
        help="How to install when this folder is outside custom_nodes (default: copy).",
    )
    parser.add_argument(
        "--skip-dependencies",
        action="store_true",
        help="Do not run pip. Useful only when requirements are already installed.",
    )
    parser.add_argument(
        "--skip-key",
        action="store_true",
        help="Do not prompt for or change the OpenRouter credential.",
    )
    parser.add_argument(
        "--replace-key",
        action="store_true",
        help="Replace an existing stored credential using hidden input.",
    )
    parser.add_argument(
        "--shared-key-file",
        type=Path,
        help="Reference an existing private key file instead of copying its secret.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Accept the first detected ComfyUI and ordinary setup defaults.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show discovery and intended actions without copying, installing, or storing a key.",
    )
    arguments = parser.parse_args(argv)
    if arguments.skip_key and (arguments.replace_key or arguments.shared_key_file):
        parser.error("--skip-key cannot be combined with --replace-key or --shared-key-file")
    if arguments.replace_key and arguments.shared_key_file:
        parser.error("--replace-key and --shared-key-file are separate setup modes")
    return arguments


def run_setup(
    arguments: argparse.Namespace,
    *,
    reporter: Optional[Reporter] = None,
    input_fn: Callable[[str], str] = input,
    getpass_fn: Callable[[str], str] = getpass.getpass,
) -> SetupPaths:
    reporter = reporter or Reporter()
    reporter.heading("OpenRouter Studio quick setup")
    reporter.info("No image or video generation will be submitted by this wizard.")

    reporter.heading("1 of 4 - Find ComfyUI")
    candidates = discover_comfy_roots(source=PROJECT_ROOT)
    comfy_root = select_comfy_root(
        candidates,
        requested=arguments.comfy_root,
        assume_yes=arguments.yes,
        input_fn=input_fn,
    )
    reporter.ok(f"ComfyUI: {comfy_root}")
    comfy_python = find_comfy_python(comfy_root, requested=arguments.comfy_python)
    version = verify_python(comfy_python)
    reporter.ok(f"ComfyUI Python: {comfy_python} ({version})")
    user_directory, probed = discover_user_directory(
        comfy_root,
        comfy_python,
        requested=arguments.user_dir,
    )
    reporter.ok(f"ComfyUI user directory: {user_directory}")
    if not probed:
        reporter.warning(
            "ComfyUI could not report its active user directory, so the standard user folder "
            "was selected. Use --user-dir if your launcher uses a custom location."
        )

    reporter.heading("2 of 4 - Install the node pack")
    installed_project, install_result = install_project(
        PROJECT_ROOT,
        comfy_root,
        method=arguments.install_method,
        dry_run=arguments.dry_run,
    )
    if arguments.dry_run:
        reporter.info(f"Dry run: {install_result} OpenRouter Studio at {installed_project}")
    else:
        reporter.ok(f"OpenRouter Studio is {install_result}: {installed_project}")

    reporter.heading("3 of 4 - Install dependencies")
    if arguments.skip_dependencies:
        reporter.warning("Dependency installation skipped by request.")
    else:
        command = install_requirements(
            comfy_python,
            installed_project if not arguments.dry_run else PROJECT_ROOT,
            dry_run=arguments.dry_run,
        )
        if arguments.dry_run:
            reporter.info("Dry run command: " + " ".join(command))
        else:
            reporter.ok("Dependencies are installed in ComfyUI's Python environment.")

    reporter.heading("4 of 4 - Configure your private key")
    if arguments.skip_key:
        reporter.info(
            "Your key will be added in ComfyUI's first-run connection screen after restart."
        )
    else:
        changed, message = configure_credential(
            user_directory,
            shared_key_file=arguments.shared_key_file,
            replace=arguments.replace_key,
            assume_yes=arguments.yes,
            dry_run=arguments.dry_run,
            input_fn=input_fn,
            getpass_fn=getpass_fn,
        )
        if changed:
            reporter.ok(message)
        else:
            reporter.info(message)

    reporter.heading("Setup complete")
    if arguments.dry_run:
        reporter.info("Nothing was changed. Run again without --dry-run when ready.")
    else:
        reporter.info("Restart ComfyUI, then find the nodes under OpenRouter Studio.")
        if arguments.skip_key:
            reporter.info("When the connection screen opens, paste your one OpenRouter key.")
        reporter.info("Image and video nodes submit to OpenRouter when queued.")
    return SetupPaths(comfy_root, comfy_python, user_directory, installed_project)


def main(argv: Optional[Sequence[str]] = None) -> int:
    reporter = Reporter()
    try:
        run_setup(_arguments(argv), reporter=reporter)
    except SetupError as exc:
        reporter.fail(str(exc))
        return 1
    except KeyboardInterrupt:
        reporter.fail("cancelled; no additional action was taken")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
