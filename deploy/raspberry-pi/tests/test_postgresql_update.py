import io
import json
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_wherehouse_ops import ops


PREVIOUS = "sha256:" + "a" * 64
CANDIDATE = "sha256:" + "b" * 64
MANIFEST = {
    "format": "wherehouse-postgresql-v1", "architecture": "arm64", "minimumVersion": "17.11",
    "version": "17.12", "imageId": CANDIDATE, "size": 1000, "sha256": "0" * 64,
}


class PostgresUpdateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = self.root / "key.pem"

    def test_manifest_rejects_cross_major_downgrade_invalid_image_and_architecture(self):
        self.assertEqual(MANIFEST, ops.validate_postgres_manifest(MANIFEST))
        for changes in ({"version": "18.1"}, {"version": "17.10"}, {"version": "17.11"},
                        {"size": True}, {"imageId": "postgres:latest"}, {"architecture": "amd64"}):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                ops.validate_postgres_manifest(MANIFEST | changes)

    def test_manifest_rejects_tampered_signature(self):
        private = self.root / "private.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                        "-out", str(private)], check=True)
        subprocess.run(["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(self.key)], check=True)
        original = self.root / "original.json"
        original.write_text(json.dumps(MANIFEST))
        signature = self.root / "original.sig"
        subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private), "-out", str(signature),
                        str(original)], check=True)

        def download(url, path, **_kwargs):
            path.write_bytes(signature.read_bytes() if url.endswith(".sig") else original.read_bytes())

        with patch.object(ops, "postgres_manifest_url", return_value=ops.POSTGRES_FEED), patch.object(
            ops, "download", side_effect=download
        ):
            self.assertEqual(MANIFEST, ops.fetch_postgres_manifest(self.root, self.key, self.root)[0])
            original.write_text(json.dumps(MANIFEST | {"version": "17.13"}))
            with self.assertRaisesRegex(RuntimeError, "signature"):
                ops.fetch_postgres_manifest(self.root, self.key, self.root)

    def test_package_cannot_override_live_image_when_loaded(self):
        def download(_url, path, _size):
            payload = json.dumps([{"RepoTags": [ops.POSTGRES_IMAGE]}]).encode()
            with tarfile.open(path, "w") as bundle:
                entry = tarfile.TarInfo("manifest.json")
                entry.size = len(payload)
                bundle.addfile(entry, io.BytesIO(payload))

        with patch.object(ops, "download", side_effect=download), patch.object(
            ops, "sha256", return_value=MANIFEST["sha256"]
        ), patch.object(ops, "postgres_command") as command, self.assertRaisesRegex(RuntimeError, "versioned image"):
            ops.load_postgres_package(MANIFEST, ops.POSTGRES_FEED, self.root)
        command.assert_not_called()

    def test_installs_only_after_local_backup_verification(self):
        state, events = self.run_update()
        self.assertEqual("completed", state["phase"])
        self.assertEqual("17.12", state["currentVersion"])
        self.assertEqual("verified.whbackup", state["backupKey"])
        self.assertEqual(["download", "stop", "backup", CANDIDATE], events)

    def test_backup_failure_keeps_previous_database(self):
        state, events = self.run_update(backup_error=True)
        self.assertEqual("rolled_back", state["phase"])
        self.assertEqual("17.11", state["currentVersion"])
        self.assertEqual(["download", "stop", "backup", PREVIOUS], events)

    def test_failure_after_switch_restores_previous_version_and_retains_backup(self):
        state, events = self.run_update(install_error=True)
        self.assertEqual("rolled_back", state["phase"])
        self.assertEqual("verified.whbackup", state["backupKey"])
        self.assertEqual([CANDIDATE, PREVIOUS], events[-2:])

    def test_readiness_retries_connection_reset_and_waits_for_expected_database_schema(self):
        checks = []

        def urlopen(url, timeout):
            self.assertGreater(timeout, 0)
            checks.append(url)
            if len(checks) == 1:
                raise ConnectionResetError("API listener restarted")
            payload = {"ready": True, "schema_version": "previous"}
            if checks.count(url) > 1:
                payload["schema_version"] = "expected"
            response = io.BytesIO(json.dumps(payload).encode())
            response.status = 200
            return response

        with patch.object(ops.request, "urlopen", side_effect=urlopen), patch.object(
            ops.time, "sleep"
        ) as sleep:
            ops.verify_http_services(database_schema="expected")

        self.assertEqual(2, sleep.call_count)
        self.assertEqual(2, checks.count("http://127.0.0.1/api/v1/system/status"))

    def test_readiness_fails_when_expected_database_schema_never_appears(self):
        with patch.object(ops.request, "urlopen") as urlopen, patch.object(
            ops, "postgres_api_schema", return_value="previous"
        ), patch.object(ops.time, "monotonic", side_effect=[0, 1, 60]), patch.object(ops.time, "sleep"):
            urlopen.return_value.__enter__.return_value.status = 200
            with self.assertRaises(subprocess.CalledProcessError) as failure:
                ops.verify_http_services(database_schema="expected")
        self.assertIn("schema changed", str(failure.exception.__cause__))

    def test_new_catalogue_requires_confirmation_of_new_version(self):
        state, events = self.run_update(manifest=MANIFEST | {"version": "17.13"})
        self.assertEqual("failed", state["phase"])
        self.assertEqual([], events)

    def test_failed_recovery_blocks_lifecycle_and_is_retried_at_startup(self):
        state, _ = self.run_update(install_error=True, recover_error=True)
        self.assertEqual("recovery_required", state["phase"])
        with self.assertRaisesRegex(RuntimeError, "needs recovery"), ops.LifecycleLock(self.root):
            self.fail("Should not permit lifecycle changes")
        with patch.object(ops, "start_postgres_image") as restart:
            ops.recover_interrupted_postgres(self.root)
        restart.assert_called_once_with(self.root, PREVIOUS, "17.11", "schema")
        self.assertEqual("rolled_back", ops.postgres_state(self.root)["phase"])

    def test_schedule_requires_checked_version_and_serializes_operations(self):
        with self.assertRaisesRegex(RuntimeError, "Check for updates"):
            ops.schedule_postgres_update(self.root, self.key, install=True, target="17.12")
        with patch.object(ops, "postgres_version", return_value="17.11"), patch.object(
            ops, "fetch_postgres_manifest", return_value=(MANIFEST, ops.POSTGRES_FEED)
        ):
            accepted, worker = ops.schedule_postgres_update(self.root, self.key, install=False)
            self.assertEqual("checking", accepted["phase"])
            with self.assertRaisesRegex(RuntimeError, "already running"):
                ops.schedule_postgres_update(self.root, self.key, install=False)
            worker.run()
        self.assertEqual("17.12", ops.postgres_state(self.root)["availableVersion"])

    def run_update(self, *, backup_error=False, install_error=False, recover_error=False, manifest=MANIFEST):
        events = []

        def backup(command):
            self.assertEqual(["create", "--provider", "local", "--verify-stored"], command[-4:])
            events.append("backup")
            if backup_error:
                raise subprocess.CalledProcessError(1, "backup")
            return {"key": "verified.whbackup"}

        def restart(_root, image, version, schema):
            self.assertEqual("17.12" if image == CANDIDATE else "17.11", version)
            self.assertEqual("schema", schema)
            events.append(image)
            if (install_error and image == CANDIDATE) or (recover_error and image == PREVIOUS):
                raise RuntimeError("Startup check failed")

        lifecycle = ops.LifecycleLock(self.root)
        lifecycle.__enter__()
        with (
            patch.object(ops, "postgres_version", return_value="17.11"),
            patch.object(ops, "fetch_postgres_manifest", return_value=(manifest, ops.POSTGRES_FEED)),
            patch.object(ops, "load_postgres_package", side_effect=lambda *_: events.append("download")),
            patch.object(ops, "postgres_container_image", return_value=PREVIOUS),
            patch.object(ops, "postgres_api_schema", return_value="schema"),
            patch.object(ops, "postgres_command"),
            patch.object(ops, "compose", side_effect=lambda _, operation, *args: events.append(operation)),
            patch.object(ops, "_json_command", side_effect=backup),
            patch.object(ops, "start_postgres_image", side_effect=restart),
            patch("sys.stderr", new_callable=io.StringIO),
        ):
            ops.run_postgres_update(self.root, self.key, {"targetVersion": "17.12", "phase": "checking"}, lifecycle)
        return ops.postgres_state(self.root), events
