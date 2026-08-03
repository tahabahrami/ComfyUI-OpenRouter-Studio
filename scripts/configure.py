#!/usr/bin/env python3
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from openrouter_studio.config import (  # noqa: E402
    ConfigurationError,
    key_status,
    link_api_key_file,
    store_api_key,
)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Configure OpenRouter Studio without putting credentials in workflows."
    )
    parser.add_argument(
        "--shared-key-file",
        metavar="PATH",
        help=(
            "Reference an existing owner-only OpenRouter key file. The key is not copied "
            "into OpenRouter Studio."
        ),
    )
    return parser.parse_args()


def main() -> int:
    arguments = _arguments()
    if arguments.shared_key_file:
        try:
            path = link_api_key_file(arguments.shared_key_file)
        except ConfigurationError as exc:
            print(f"Configuration failed: {exc}", file=sys.stderr)
            return 1
        print(f"Secure shared-credential reference stored at {path}")
        print("Restart ComfyUI if this node pack was already loaded.")
        return 0

    current = key_status()
    if current["configured"]:
        print(f"OpenRouter is already configured via {current['source']}.")
        answer = input("Replace the stored credential file? [y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            return 0
    key = getpass.getpass("Paste your OpenRouter API key (input is hidden): ").strip()
    try:
        path = store_api_key(key)
    except ConfigurationError as exc:
        print(f"Configuration failed: {exc}", file=sys.stderr)
        return 1
    print(f"Credential stored securely at {path}")
    print("Restart ComfyUI so queued workflows use the new credential.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
