from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Any, Union


class ConfigurationError(RuntimeError):
    """Raised when secure local configuration is missing or unsafe."""


PathLike = Union[str, os.PathLike[str]]


def _validate_api_key(value: str) -> str:
    key = value.strip()
    if (
        len(key) < 16
        or len(key) > 4_096
        or any(char.isspace() for char in key)
        or "\x00" in key
    ):
        raise ConfigurationError("The OpenRouter API key does not look valid")
    return key


def data_directory() -> Path:
    override = os.environ.get("OPENROUTER_STUDIO_DATA_DIR", "").strip()
    if override:
        root = Path(override).expanduser()
    else:
        try:
            import folder_paths  # type: ignore

            root = Path(folder_paths.get_user_directory()) / "__openrouter_studio"
        except Exception:
            root = Path.home() / ".config" / "comfyui-openrouter-studio"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        root.chmod(0o700)
    return root


def credentials_path() -> Path:
    return data_directory() / "credentials.json"


def _assert_private_file(path: Path) -> None:
    if os.name == "nt" or not path.exists():
        return
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        raise ConfigurationError(
            f"OpenRouter credentials file is too permissive ({oct(mode)}). "
            f"Run: chmod 600 {path}"
        )


def _shared_key_path(value: PathLike) -> Path:
    """Validate a reference to an owner-private, regular credential file.

    Linking a file deliberately inspects metadata only. The secret is read only
    when a request needs authentication, so setup tools and workflows never
    need to receive or duplicate it.
    """

    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        raise ConfigurationError("The shared OpenRouter credential path must be absolute")
    if candidate.is_symlink():
        raise ConfigurationError("The shared OpenRouter credential file cannot be a symlink")
    try:
        details = candidate.stat()
    except OSError as exc:
        raise ConfigurationError("The shared OpenRouter credential file is unavailable") from exc
    if not stat.S_ISREG(details.st_mode):
        raise ConfigurationError("The shared OpenRouter credential path must be a regular file")
    if details.st_size < 16 or details.st_size > 4_096:
        raise ConfigurationError("The shared OpenRouter credential file has an invalid size")
    if os.name != "nt":
        if hasattr(os, "getuid") and details.st_uid != os.getuid():
            raise ConfigurationError(
                "The shared OpenRouter credential file must be owned by the ComfyUI user"
            )
        mode = stat.S_IMODE(details.st_mode)
        if mode & 0o077:
            raise ConfigurationError(
                f"The shared OpenRouter credential file is too permissive ({oct(mode)}). "
                f"Run: chmod 600 {candidate}"
            )
    return candidate.resolve(strict=True)


def _read_shared_api_key(value: PathLike) -> str:
    path = _shared_key_path(value)
    flags = os.O_RDONLY
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
        try:
            details = os.fstat(descriptor)
            if (
                not stat.S_ISREG(details.st_mode)
                or details.st_size < 16
                or details.st_size > 4_096
            ):
                raise ConfigurationError(
                    "The shared OpenRouter credential path must remain a small regular file"
                )
            if os.name != "nt":
                if hasattr(os, "getuid") and details.st_uid != os.getuid():
                    raise ConfigurationError(
                        "The shared OpenRouter credential file must remain owned by the "
                        "ComfyUI user"
                    )
                mode = stat.S_IMODE(details.st_mode)
                if mode & 0o077:
                    raise ConfigurationError(
                        "The shared OpenRouter credential file must remain owner-only"
                    )
            raw = os.read(descriptor, 4_097)
        finally:
            os.close(descriptor)
    except ConfigurationError:
        raise
    except OSError as exc:
        raise ConfigurationError("Could not read the shared OpenRouter credential file") from exc
    if len(raw) > 4_096:
        raise ConfigurationError("The shared OpenRouter credential file is too large")
    try:
        return _validate_api_key(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ConfigurationError(
            "The shared OpenRouter credential file must contain UTF-8 text"
        ) from exc


def read_config() -> dict[str, Any]:
    path = credentials_path()
    if not path.exists():
        return {}
    _assert_private_file(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"Could not read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ConfigurationError(f"{path} must contain a JSON object")
    return value


def write_config(value: dict[str, Any]) -> Path:
    directory = data_directory()
    target = credentials_path()
    payload = json.dumps(value, indent=2, sort_keys=True) + "\n"
    fd, temp_name = tempfile.mkstemp(prefix="credentials.", suffix=".tmp", dir=directory)
    temp_path = Path(temp_name)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
        if os.name != "nt":
            target.chmod(0o600)
    finally:
        if temp_path.exists():
            temp_path.unlink()
    return target


def store_api_key(api_key: str) -> Path:
    key = _validate_api_key(api_key)
    current = read_config()
    current["api_key"] = key
    current.pop("api_key_file", None)
    return write_config(current)


def link_api_key_file(path: PathLike) -> Path:
    shared_path = _shared_key_path(path)
    current = read_config()
    current["api_key_file"] = str(shared_path)
    current.pop("api_key", None)
    return write_config(current)


def delete_stored_api_key() -> bool:
    path = credentials_path()
    if not path.exists():
        return False
    current = read_config()
    current.pop("api_key", None)
    current.pop("api_key_file", None)
    if current:
        write_config(current)
    else:
        path.unlink()
    return True


def resolve_api_key() -> tuple[str, str]:
    env_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if env_key:
        return _validate_api_key(env_key), "OPENROUTER_API_KEY environment variable"
    config = read_config()
    file_key = str(config.get("api_key", "")).strip()
    if file_key:
        return _validate_api_key(file_key), "private OpenRouter Studio credential file"
    shared_file = str(config.get("api_key_file", "")).strip()
    if shared_file:
        return _read_shared_api_key(shared_file), "shared credential file"
    raise ConfigurationError(
        "OpenRouter API key is not configured. Run scripts/configure.py locally or set "
        "OPENROUTER_API_KEY before starting ComfyUI. Never place the key in a workflow widget."
    )


def key_status() -> dict[str, Any]:
    try:
        _, source = resolve_api_key()
        return {"configured": True, "source": source}
    except ConfigurationError as exc:
        return {"configured": False, "source": None, "message": str(exc)}


def attribution_headers() -> dict[str, str]:
    headers: dict[str, str] = {}
    title = os.environ.get("OPENROUTER_APP_TITLE", "ComfyUI OpenRouter Studio").strip()
    referer = os.environ.get("OPENROUTER_APP_REFERER", "").strip()
    if title:
        headers["X-OpenRouter-Title"] = title
    if referer:
        headers["HTTP-Referer"] = referer
    return headers


def redact(value: str, *, keep: int = 4) -> str:
    if not value:
        return ""
    if len(value) <= keep * 2:
        return "*" * len(value)
    return f"{value[:keep]}…{value[-keep:]}"
