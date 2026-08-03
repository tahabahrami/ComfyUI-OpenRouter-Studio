from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openrouter_studio import config, ledger


class IsolatedDataDirectoryTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.environment = patch.dict(
            os.environ,
            {"OPENROUTER_STUDIO_DATA_DIR": self.temp_dir.name},
            clear=True,
        )
        self.environment.start()

    def tearDown(self) -> None:
        self.environment.stop()
        self.temp_dir.cleanup()


class ConfigurationTests(IsolatedDataDirectoryTestCase):
    def test_secure_file_round_trip_and_environment_precedence(self) -> None:
        stored_key = "sk-or-v1-stored-example-key"
        env_key = "sk-or-v1-environment-example-key"
        path = config.store_api_key(stored_key)

        self.assertEqual(config.read_config(), {"api_key": stored_key})
        self.assertEqual(
            config.resolve_api_key(),
            (stored_key, "private OpenRouter Studio credential file"),
        )
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)

        with patch.dict(os.environ, {"OPENROUTER_API_KEY": env_key}, clear=False):
            self.assertEqual(
                config.resolve_api_key(),
                (env_key, "OPENROUTER_API_KEY environment variable"),
            )

    def test_invalid_key_is_not_written(self) -> None:
        with self.assertRaisesRegex(config.ConfigurationError, "does not look valid"):
            config.store_api_key("too-short")
        with self.assertRaisesRegex(config.ConfigurationError, "does not look valid"):
            config.store_api_key("long key containing whitespace")
        self.assertFalse(config.credentials_path().exists())

    def test_shared_key_file_is_referenced_without_copying_secret(self) -> None:
        shared = Path(self.temp_dir.name) / "central-openrouter-key"
        fake_key = "sk-or-v1-shared-example-key"
        shared.write_text(fake_key + "\n", encoding="utf-8")
        if os.name != "nt":
            shared.chmod(0o600)

        credential_config = config.link_api_key_file(shared)

        self.assertEqual(config.read_config(), {"api_key_file": str(shared.resolve())})
        self.assertNotIn(fake_key, credential_config.read_text(encoding="utf-8"))
        self.assertEqual(
            config.resolve_api_key(),
            (fake_key, "shared credential file"),
        )
        status_text = str(config.key_status())
        self.assertNotIn(fake_key, status_text)
        self.assertNotIn(str(shared), status_text)

    def test_environment_then_direct_key_take_precedence_over_shared_reference(self) -> None:
        shared = Path(self.temp_dir.name) / "central-openrouter-key"
        shared.write_text("sk-or-v1-shared-lowest-precedence\n", encoding="utf-8")
        if os.name != "nt":
            shared.chmod(0o600)
        direct_key = "sk-or-v1-direct-config-precedence"
        env_key = "sk-or-v1-environment-top-precedence"
        config.write_config(
            {
                "api_key": direct_key,
                "api_key_file": str(shared.resolve()),
            }
        )

        self.assertEqual(
            config.resolve_api_key(),
            (direct_key, "private OpenRouter Studio credential file"),
        )
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": env_key}, clear=False):
            self.assertEqual(
                config.resolve_api_key(),
                (env_key, "OPENROUTER_API_KEY environment variable"),
            )

    def test_direct_and_shared_configuration_replace_each_other(self) -> None:
        shared = Path(self.temp_dir.name) / "central-openrouter-key"
        shared.write_text("sk-or-v1-shared-example-key\n", encoding="utf-8")
        if os.name != "nt":
            shared.chmod(0o600)

        config.store_api_key("sk-or-v1-direct-example-key")
        config.link_api_key_file(shared)
        self.assertNotIn("api_key", config.read_config())
        config.store_api_key("sk-or-v1-new-direct-example-key")
        self.assertNotIn("api_key_file", config.read_config())

    def test_shared_key_path_must_be_absolute_and_regular(self) -> None:
        with self.assertRaisesRegex(config.ConfigurationError, "must be absolute"):
            config.link_api_key_file("relative-key-file")
        with self.assertRaisesRegex(config.ConfigurationError, "regular file"):
            config.link_api_key_file(Path(self.temp_dir.name))

    @unittest.skipIf(os.name == "nt", "POSIX permission contract")
    def test_permissive_shared_key_file_is_rejected(self) -> None:
        shared = Path(self.temp_dir.name) / "central-openrouter-key"
        shared.write_text("sk-or-v1-shared-example-key\n", encoding="utf-8")
        shared.chmod(0o644)
        with self.assertRaisesRegex(config.ConfigurationError, "too permissive"):
            config.link_api_key_file(shared)

    @unittest.skipIf(os.name == "nt", "POSIX permission contract")
    def test_shared_key_symlink_is_rejected(self) -> None:
        shared = Path(self.temp_dir.name) / "central-openrouter-key"
        shared.write_text("sk-or-v1-shared-example-key\n", encoding="utf-8")
        shared.chmod(0o600)
        symlink = Path(self.temp_dir.name) / "linked-openrouter-key"
        symlink.symlink_to(shared)

        with self.assertRaisesRegex(config.ConfigurationError, "cannot be a symlink"):
            config.link_api_key_file(symlink)

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "getuid"), "POSIX owner contract")
    def test_open_descriptor_is_rechecked_for_owner(self) -> None:
        shared = Path(self.temp_dir.name) / "central-openrouter-key"
        shared.write_text("sk-or-v1-shared-example-key\n", encoding="utf-8")
        shared.chmod(0o600)
        config.link_api_key_file(shared)
        real_fstat = os.fstat

        def foreign_owner(descriptor: int):
            details = real_fstat(descriptor)
            values = list(details)
            values[4] = os.getuid() + 1
            return os.stat_result(values)

        with patch.object(config.os, "fstat", side_effect=foreign_owner):
            with self.assertRaisesRegex(config.ConfigurationError, "remain owned"):
                config.resolve_api_key()

    @unittest.skipIf(os.name == "nt", "POSIX permission contract")
    def test_open_descriptor_is_rechecked_for_owner_only_mode(self) -> None:
        shared = Path(self.temp_dir.name) / "central-openrouter-key"
        shared.write_text("sk-or-v1-shared-example-key\n", encoding="utf-8")
        shared.chmod(0o600)
        config.link_api_key_file(shared)
        real_fstat = os.fstat

        def permissive_mode(descriptor: int):
            details = real_fstat(descriptor)
            values = list(details)
            values[0] = (details.st_mode & ~0o777) | 0o644
            return os.stat_result(values)

        with patch.object(config.os, "fstat", side_effect=permissive_mode):
            with self.assertRaisesRegex(config.ConfigurationError, "remain owner-only"):
                config.resolve_api_key()

    def test_invalid_shared_secret_is_never_echoed_or_persisted(self) -> None:
        shared = Path(self.temp_dir.name) / "central-openrouter-key"
        invalid_secret = "sk-or-v1 invalid fake secret material"
        shared.write_text(invalid_secret + "\n", encoding="utf-8")
        if os.name != "nt":
            shared.chmod(0o600)
        credential_config = config.link_api_key_file(shared)

        with self.assertRaises(config.ConfigurationError) as raised:
            config.resolve_api_key()
        self.assertNotIn(invalid_secret, str(raised.exception))
        self.assertNotIn(invalid_secret, credential_config.read_text(encoding="utf-8"))

    @unittest.skipIf(os.name == "nt", "POSIX permission contract")
    def test_permissive_credentials_file_is_rejected(self) -> None:
        path = config.write_config({"api_key": "sk-or-v1-example-secure-key"})
        path.chmod(0o644)
        with self.assertRaisesRegex(config.ConfigurationError, "too permissive"):
            config.read_config()

    def test_delete_key_and_status_for_missing_configuration(self) -> None:
        self.assertFalse(config.delete_stored_api_key())
        config.store_api_key("sk-or-v1-example-secure-key")
        self.assertTrue(config.key_status()["configured"])
        self.assertTrue(config.delete_stored_api_key())
        self.assertFalse(config.credentials_path().exists())
        status = config.key_status()
        self.assertFalse(status["configured"])
        self.assertIn("not configured", status["message"])

    def test_deleting_reference_does_not_delete_shared_key_file(self) -> None:
        shared = Path(self.temp_dir.name) / "central-openrouter-key"
        shared.write_text("sk-or-v1-shared-example-key\n", encoding="utf-8")
        if os.name != "nt":
            shared.chmod(0o600)
        config.link_api_key_file(shared)

        self.assertTrue(config.delete_stored_api_key())
        self.assertTrue(shared.exists())
        self.assertFalse(config.credentials_path().exists())

    def test_attribution_headers_and_redaction(self) -> None:
        with patch.dict(
            os.environ,
            {
                "OPENROUTER_APP_TITLE": "My Comfy Studio",
                "OPENROUTER_APP_REFERER": "https://example.invalid/app",
            },
            clear=False,
        ):
            self.assertEqual(
                config.attribution_headers(),
                {
                    "X-OpenRouter-Title": "My Comfy Studio",
                    "HTTP-Referer": "https://example.invalid/app",
                },
            )
        self.assertEqual(config.redact("1234567890", keep=2), "12…90")
        self.assertEqual(config.redact("short", keep=4), "*****")


class LedgerTests(IsolatedDataDirectoryTestCase):
    def test_job_lifecycle_is_persisted_and_resolvable_by_both_ids(self) -> None:
        summary = {
            "model": "bytedance/seedance-2.0-fast",
            "prompt": {"sha256": "redacted", "chars": 6},
        }
        fingerprint = {"model": "bytedance/seedance-2.0-fast", "prompt": "stable"}
        local_id = ledger.create_job(
            media_type="video",
            model_id="bytedance/seedance-2.0-fast",
            prompt="stable",
            request_summary=summary,
            request_fingerprint=fingerprint,
            estimated_cost=0.6048,
        )
        prepared = ledger.get_job(local_id)
        assert prepared is not None

        self.assertEqual(prepared["status"], "prepared")
        self.assertEqual(prepared["request_summary"], summary)
        self.assertEqual(prepared["request_hash"], ledger.canonical_hash(fingerprint))
        self.assertEqual(prepared["prompt_hash"], ledger.prompt_hash("stable"))
        self.assertNotIn("stable", str(prepared["request_summary"]))
        self.assertAlmostEqual(prepared["estimated_cost"], 0.6048)

        output = Path(self.temp_dir.name) / "output.mp4"
        ledger.update_job(
            local_id,
            provider_job_id="provider-job-123",
            status="completed",
            output_path=str(output),
            actual_cost=0.59,
            ignored_field="must not be written",
        )
        completed = ledger.get_job("provider-job-123")
        assert completed is not None
        self.assertEqual(completed["local_job_id"], local_id)
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["output_path"], str(output))
        self.assertAlmostEqual(completed["actual_cost"], 0.59)
        self.assertNotIn("ignored_field", completed)

    def test_hashes_are_canonical_and_prompt_sensitive(self) -> None:
        self.assertEqual(
            ledger.canonical_hash({"a": 1, "b": [2, 3]}),
            ledger.canonical_hash({"b": [2, 3], "a": 1}),
        )
        self.assertNotEqual(ledger.prompt_hash("one"), ledger.prompt_hash("two"))

    def test_recent_jobs_bounds_limit_and_database_is_private(self) -> None:
        for index in range(3):
            ledger.create_job(
                media_type="image",
                model_id="openai/gpt-image-2",
                prompt=f"prompt {index}",
                request_summary={"index": index},
                request_fingerprint={"index": index},
            )

        self.assertEqual(len(ledger.recent_jobs(limit=2)), 2)
        self.assertEqual(len(ledger.recent_jobs(limit=0)), 1)
        self.assertEqual(len(ledger.recent_jobs(limit=1000)), 3)
        path = ledger.database_path()
        self.assertTrue(path.exists())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
