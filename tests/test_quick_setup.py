from __future__ import annotations

import io
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import quick_setup


def make_comfy_root(base: Path) -> Path:
    root = base / "ComfyUI"
    (root / "custom_nodes").mkdir(parents=True)
    (root / "main.py").write_text("# fake ComfyUI\n", encoding="utf-8")
    return root


def make_pack(base: Path, name: str = "source-pack") -> Path:
    pack = base / name
    (pack / "openrouter_studio").mkdir(parents=True)
    (pack / "__init__.py").write_text("", encoding="utf-8")
    (pack / "requirements.txt").write_text("fake-package==1\n", encoding="utf-8")
    (pack / "openrouter_studio" / "config.py").write_text("", encoding="utf-8")
    return pack


class DiscoveryTests(unittest.TestCase):
    def test_installation_is_discovered_from_custom_nodes_location(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = make_comfy_root(Path(raw))
            source = make_pack(root / "custom_nodes", "ComfyUI-OpenRouter-Studio")

            with patch.object(quick_setup.sys, "executable", str(Path(raw) / "system-python")):
                discovered = quick_setup.discover_comfy_roots(
                    source=source,
                    current_directory=source,
                    common_candidates=[],
                )

            self.assertEqual(discovered, [root.resolve()])

    def test_portable_parent_normalizes_to_nested_comfyui(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            portable = Path(raw) / "ComfyUI_windows_portable"
            root = make_comfy_root(portable)
            self.assertEqual(quick_setup.normalize_comfy_root(portable), root.resolve())

    def test_python_prefers_comfy_venv_and_requested_path_wins(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = make_comfy_root(Path(raw))
            if os.name == "nt":
                bundled = root / ".venv" / "Scripts" / "python.exe"
            else:
                bundled = root / ".venv" / "bin" / "python"
            bundled.parent.mkdir(parents=True)
            bundled.write_text("", encoding="utf-8")

            self.assertEqual(quick_setup.find_comfy_python(root), bundled.absolute())
            self.assertEqual(
                quick_setup.find_comfy_python(root, requested=sys.executable),
                Path(sys.executable).absolute(),
            )

    @unittest.skipIf(os.name == "nt", "symlinked venv launchers are Unix-specific")
    def test_python_keeps_venv_symlink_instead_of_resolving_to_base(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            root = make_comfy_root(base)
            base_python = base / "standalone-env" / "bin" / "python3.13"
            base_python.parent.mkdir(parents=True)
            base_python.write_text("", encoding="utf-8")
            standalone_python = base / "standalone-env" / "bin" / "python"
            standalone_python.symlink_to(base_python)
            venv_python = root / ".venv" / "bin" / "python"
            venv_python.parent.mkdir(parents=True)
            venv_python.symlink_to(base_python)

            selected = quick_setup.find_comfy_python(root)

            self.assertEqual(selected, venv_python.absolute())
            self.assertNotEqual(selected, base_python.resolve())
            self.assertEqual(
                quick_setup.find_comfy_python(root, requested=venv_python),
                venv_python.absolute(),
            )

    def test_user_directory_is_read_from_marker_only(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = make_comfy_root(Path(raw))
            user = Path(raw) / "custom-user"

            def runner(*_args, **_kwargs):
                return subprocess.CompletedProcess(
                    [],
                    0,
                    stdout=f"startup noise\n{quick_setup.USER_MARKER}{user}\n",
                    stderr="",
                )

            detected, probed = quick_setup.discover_user_directory(
                root, Path(sys.executable), runner=runner
            )
            self.assertTrue(probed)
            self.assertEqual(detected, user.resolve())


class InstallationTests(unittest.TestCase):
    def test_optional_launchers_never_forward_arguments_or_credentials(self) -> None:
        mac = (quick_setup.PROJECT_ROOT / "setup_mac.command").read_text(encoding="utf-8")
        windows = (quick_setup.PROJECT_ROOT / "setup_windows.bat").read_text(encoding="utf-8")

        self.assertIn("scripts/quick_setup.py", mac)
        self.assertIn("scripts\\quick_setup.py", windows)
        self.assertIn("--skip-key", mac)
        self.assertIn("--skip-key", windows)
        for launcher in (mac, windows):
            self.assertNotIn("OPENROUTER_API_KEY", launcher)
            self.assertNotIn("--api-key", launcher)
            self.assertNotIn('"$@"', launcher)
            self.assertNotIn("%*", launcher)

    def test_already_cloned_custom_node_is_reused(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = make_comfy_root(Path(raw))
            source = make_pack(root / "custom_nodes", "my-openrouter-studio-clone")

            installed, action = quick_setup.install_project(source, root)

            self.assertEqual(installed, source.resolve())
            self.assertEqual(action, "already installed")

    def test_copy_install_is_non_destructive_and_omits_caches(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            root = make_comfy_root(base / "install")
            source = make_pack(base, "download")
            (source / "README.md").write_text("hello\n", encoding="utf-8")
            (source / "__pycache__").mkdir()
            (source / "__pycache__" / "secret.pyc").write_bytes(b"cache")
            (source / ".env").write_text("OPENROUTER_API_KEY=do-not-copy\n", encoding="utf-8")
            (source / "credentials.json").write_text("{}", encoding="utf-8")
            (source / "jobs.sqlite3").write_bytes(b"private-ledger")
            (source / "output").mkdir()
            (source / "output" / "generated.png").write_bytes(b"private-output")

            installed, action = quick_setup.install_project(source, root, method="copy")

            self.assertEqual(action, "copied")
            self.assertEqual(installed, root / "custom_nodes" / quick_setup.PACK_DIRECTORY_NAME)
            self.assertEqual((installed / "README.md").read_text(encoding="utf-8"), "hello\n")
            self.assertFalse((installed / "__pycache__").exists())
            self.assertFalse((installed / ".env").exists())
            self.assertFalse((installed / "credentials.json").exists())
            self.assertFalse((installed / "jobs.sqlite3").exists())
            self.assertFalse((installed / "output").exists())

    def test_conflicting_destination_is_never_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            root = make_comfy_root(base / "install")
            source = make_pack(base, "download")
            destination = root / "custom_nodes" / quick_setup.PACK_DIRECTORY_NAME
            destination.mkdir()
            sentinel = destination / "belongs-to-user.txt"
            sentinel.write_text("keep me", encoding="utf-8")

            with self.assertRaisesRegex(quick_setup.SetupError, "Nothing was replaced"):
                quick_setup.install_project(source, root)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep me")

    def test_dependency_runner_uses_selected_python_and_strips_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            project = make_pack(Path(raw))
            captured = {}

            def runner(command, **kwargs):
                captured["command"] = command
                captured["environment"] = kwargs["env"]
                return subprocess.CompletedProcess(command, 0)

            with patch.dict(
                os.environ,
                {
                    "OPENROUTER_API_KEY": "sk-or-v1-fake-pip-secret",
                    "OPENROUTER_STUDIO_DATA_DIR": "/fake/private/path",
                },
                clear=False,
            ):
                quick_setup.install_requirements(
                    Path(sys.executable), project, dry_run=False, runner=runner
                )

            self.assertEqual(captured["command"][0], sys.executable)
            self.assertEqual(
                captured["command"][1:4], ["-m", "pip", "--disable-pip-version-check"]
            )
            self.assertNotIn("OPENROUTER_API_KEY", captured["environment"])
            self.assertNotIn("OPENROUTER_STUDIO_DATA_DIR", captured["environment"])


class CredentialWizardTests(unittest.TestCase):
    def test_hidden_fake_key_is_stored_in_selected_user_dir_and_never_printed(self) -> None:
        fake_key = "sk-or-v1-quick-setup-fake-key"
        with tempfile.TemporaryDirectory() as raw:
            user = Path(raw) / "ComfyUI-user"
            output = io.StringIO()
            reporter = quick_setup.Reporter(output=output, error=output)

            with patch.dict(os.environ, {}, clear=True):
                changed, message = quick_setup.configure_credential(
                    user,
                    assume_yes=True,
                    getpass_fn=lambda _prompt: fake_key,
                )
                credential = user / "__openrouter_studio" / "credentials.json"

            reporter.ok(message)
            visible = output.getvalue()
            self.assertTrue(changed)
            self.assertTrue(credential.exists())
            self.assertNotIn(fake_key, visible)
            self.assertIn("stored securely", visible)
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(credential.stat().st_mode), 0o600)

    def test_existing_environment_key_is_kept_without_hidden_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            with patch.dict(
                os.environ,
                {"OPENROUTER_API_KEY": "sk-or-v1-fake-environment-key"},
                clear=True,
            ):
                changed, message = quick_setup.configure_credential(
                    Path(raw),
                    getpass_fn=lambda _prompt: self.fail("getpass should not be called"),
                )
            self.assertFalse(changed)
            self.assertIn("environment variable", message)
            self.assertNotIn("sk-or-v1", message)

    def test_environment_key_prevents_ineffective_shared_file_write(self) -> None:
        fake_environment_key = "sk-or-v1-fake-environment-key"
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            shared = base / "shared-key"
            shared.write_text("sk-or-v1-fake-shared-key\n", encoding="utf-8")
            if os.name != "nt":
                shared.chmod(0o600)
            user = base / "user"
            with patch.dict(
                os.environ,
                {"OPENROUTER_API_KEY": fake_environment_key},
                clear=True,
            ):
                changed, message = quick_setup.configure_credential(
                    user,
                    shared_key_file=shared,
                )

            self.assertFalse(changed)
            self.assertIn("environment variable", message)
            self.assertFalse((user / "__openrouter_studio" / "credentials.json").exists())
            self.assertNotIn(fake_environment_key, message)

    def test_end_of_input_skips_key_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            changed, message = quick_setup.configure_credential(
                Path(raw) / "user",
                input_fn=lambda _prompt: (_ for _ in ()).throw(EOFError()),
            )
            self.assertFalse(changed)
            self.assertIn("interactively", message)

    def test_dry_run_does_not_prompt_or_write(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            user = Path(raw) / "user"
            changed, message = quick_setup.configure_credential(
                user,
                dry_run=True,
                input_fn=lambda _prompt: self.fail("input should not be called"),
                getpass_fn=lambda _prompt: self.fail("getpass should not be called"),
            )
            self.assertFalse(changed)
            self.assertIn("dry run", message)
            self.assertFalse(user.exists())


if __name__ == "__main__":
    unittest.main()
