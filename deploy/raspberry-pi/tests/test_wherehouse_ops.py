import importlib.util
import base64
import os
import tempfile
import unittest
import json
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import MagicMock, patch

MODULE_PATH = Path(__file__).parents[1] / "wherehouse-ops"
SPEC = importlib.util.spec_from_loader(
    "wherehouse_ops", SourceFileLoader("wherehouse_ops", str(MODULE_PATH))
)
assert SPEC and SPEC.loader
ops = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ops)


class FirstBootTests(unittest.TestCase):
    def test_health_status_reports_version_services_storage_and_backup(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            ops, "_command_health", return_value="healthy"
        ):
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/appliance.env").write_text(
                "WHEREHOUSE_VERSION=0.1.1\nAPPLIANCE_IMAGE_VERSION=0.1.1\n"
                "POSTGRES_USER=wherehouse\nPOSTGRES_DB=wherehouse\n"
            )
            status = ops.health_status(root)
        self.assertEqual("0.1.1", status["version"])
        self.assertEqual("healthy", status["services"]["updater"])
        self.assertEqual("internal", status["storage"]["primary"])
        self.assertEqual("none recorded", status["backup"])
    def test_storage_discovery_excludes_root_and_accepts_usb_without_sdx_assumption(self):
        blockdevices = {"blockdevices": [
            {"name": "/dev/mmcblk0", "type": "disk", "size": 32, "tran": None, "serial": "root-disk",
             "children": [{"name": "/dev/mmcblk0p2", "size": 30, "type": "part", "uuid": "root", "mountpoints": ["/"]}]},
            {"name": "/dev/nvme9n1", "type": "disk", "size": 4_000, "tran": "usb", "model": "External SSD", "serial": "usb-123",
             "children": [{"name": "/dev/nvme9n1p1", "size": 4_000, "type": "part", "fstype": "ext4", "uuid": "abcd-1234", "mountpoints": []}]},
        ]}
        with tempfile.TemporaryDirectory() as directory, patch.object(ops, "_json_command", return_value=blockdevices), patch.object(
            ops, "_protected_devices", return_value={"/dev/mmcblk0", "/dev/mmcblk0p2"}
        ):
            devices = ops.list_storage_devices(Path(directory))
        self.assertFalse(devices[0]["selectable"])
        self.assertEqual("Operating system storage is protected", devices[0]["unselectableReason"])
        self.assertTrue(devices[1]["selectable"])
        self.assertEqual("abcd-1234", devices[1]["filesystemUuid"])

    def test_destructive_storage_confirmation_and_uuid_validation_are_strict(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "exact confirmation"):
                ops.prepare_storage(Path(directory), "/dev/usb", "/dev/usb", "yes")
            with self.assertRaisesRegex(RuntimeError, "Invalid filesystem UUID"):
                ops.migrate_storage(Path(directory), "$(touch /tmp/nope)")

    def test_storage_setup_resumes_only_the_prepared_drive_without_formatting(self):
        filesystem = "7c574844-f60a-49ef-a208-78d453504b63"
        device = {"id": "stable-hardware-id", "filesystemUuid": filesystem,
                  "filesystem": "ext4", "mountPoints": []}
        with tempfile.TemporaryDirectory() as directory, patch.object(
            ops, "verify_appliance_data_mounts",
        ), patch.object(ops, "_selected_disk", return_value=device), patch.object(
            ops, "prepare_storage",
        ) as prepare, patch.object(ops, "migrate_storage") as migrate:
            root = Path(directory)
            state = ops.read_storage_state(root)
            state.update(device={"id": device["id"]}, filesystemUuid=filesystem, phase="prepared")
            ops.write_storage_state(root, state)
            with self.assertRaisesRegex(RuntimeError, "identity changed"):
                ops.schedule_storage_setup(root, "wrong-disk", filesystem, "")
            accepted, worker = ops.schedule_storage_setup(root, device["id"], filesystem, "")
            self.assertEqual("migrating", accepted["phase"])
            migrate.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "already running"):
                ops.schedule_storage_setup(root, device["id"], filesystem, "")
            worker.start()
            worker.join(timeout=2)
            prepare.assert_not_called()
            migrate.assert_called_once_with(root, filesystem, locked=True)

    def test_storage_setup_validates_mounts_before_erasing(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            ops, "verify_appliance_data_mounts", side_effect=RuntimeError("legacy Docker volumes")
        ), patch.object(ops, "prepare_storage") as prepare:
            root = Path(directory)
            with self.assertRaisesRegex(RuntimeError, "legacy Docker volumes"):
                ops.schedule_storage_setup(root, "drive-id", None, ops.STORAGE_CONFIRMATION)
            self.assertEqual("healthy", ops.read_storage_state(root)["phase"])
            prepare.assert_not_called()

    def test_nas_is_disabled_by_default_and_credentials_are_validated_before_commands(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertFalse(ops.read_storage_state(root)["nas"]["enabled"])
            with self.assertRaisesRegex(RuntimeError, "external primary storage"):
                ops.configure_nas(root, True, "valid_user", "long-enough-password")

    def test_remote_administration_installs_only_public_key_with_secure_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory); root = base / "data"; (root / "config").mkdir(parents=True)
            home = base / "home"; config = base / "sshd.conf"; sudoers = base / "sudoers"
            key_type = b"ssh-ed25519"
            key = "ssh-ed25519 " + base64.b64encode(len(key_type).to_bytes(4, "big") + key_type + b"test-public-key-data").decode()
            def command(args, **_kwargs):
                result = MagicMock(returncode=1 if args[0] == "id" else 0)
                if args[:3] == ["openssl", "passwd", "-6"]: result.stdout = "$6$discarded$hash\n"
                return result
            with patch.object(ops, "SSH_HOME", home), patch.object(ops, "SSH_CONFIG", config), \
                 patch.object(ops, "SSH_SUDOERS", sudoers), patch.object(ops, "SSH_RUNTIME_DIR", base / "run/sshd"), \
                 patch.object(ops.subprocess, "run", side_effect=command), \
                 patch.object(ops.shutil, "chown"):
                status = ops.configure_remote_admin(root, True, key)
            self.assertTrue(status["enabled"])
            self.assertNotIn("publicKey", status)
            self.assertEqual(key + "\n", (home / ".ssh/authorized_keys").read_text())
            self.assertEqual(0o700, (home / ".ssh").stat().st_mode & 0o777)
            self.assertEqual(0o600, (home / ".ssh/authorized_keys").stat().st_mode & 0o777)
            self.assertNotIn(key, (root / "config/remote-admin-state.json").read_text())

    def test_remote_administration_is_disabled_by_default_and_rejects_private_material(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertFalse(ops.remote_admin_status(root)["enabled"])
            with self.assertRaisesRegex(RuntimeError, "public key"):
                ops.validate_ssh_public_key("-----BEGIN OPENSSH PRIVATE KEY-----")

    def test_initialization_is_idempotent_and_persists_secrets(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(ops, "ensure_ssh_host_keys"):
            root = Path(directory)
            self.assertTrue(ops.initialize(root, "wherehouse", "1.2.3", "2026-09-03"))
            original = (root / "config/appliance.env").read_text()
            self.assertFalse(ops.initialize(root, "different", "9.9.9", "later"))
            self.assertEqual(original, (root / "config/appliance.env").read_text())
            values = ops.parse_env(root / "config/appliance.env")
            self.assertEqual(36, len(values["INSTANCE_ID"]))
            self.assertGreater(len(values["POSTGRES_PASSWORD"]), 30)
            self.assertGreater(len(values["APP_SECRET"]), 60)
            self.assertEqual(0o600, os.stat(root / "config/appliance.env").st_mode & 0o777)

    def test_partial_configuration_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(ops, "ensure_ssh_host_keys"):
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/appliance.env").write_text("INSTANCE_ID=existing\n")
            with self.assertRaisesRegex(RuntimeError, "Incomplete"):
                ops.initialize(root, "wherehouse", "1", "today")

    def test_first_boot_generates_unique_ssh_host_keys_when_image_has_none(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            ops, "SSH_HOST_KEY_DIR", Path(directory)
        ), patch.object(ops.subprocess, "run") as run:
            ops.ensure_ssh_host_keys()
        run.assert_called_once_with(["ssh-keygen", "-A"], check=True,
                                    stdout=ops.subprocess.DEVNULL, stderr=ops.subprocess.DEVNULL)

    def test_low_space_fails_before_startup(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            ops.shutil, "disk_usage"
        ) as usage:
            usage.return_value.free = 99
            with self.assertRaisesRegex(RuntimeError, "Insufficient"):
                ops.validate_storage(Path(directory), minimum_free=100)

    def test_container_payload_is_loaded_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config").mkdir()
            with patch.object(ops, "INSTALL_DIR", root), patch.object(
                ops.subprocess, "run"
            ) as run:
                images = root / "deploy/raspberry-pi/images"
                images.mkdir(parents=True)
                (images / "runtime.tar").touch()
                ops.load_images(root)
                ops.load_images(root)
                run.assert_called_once()

    def test_factory_reset_requires_deliberate_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(RuntimeError, "exact confirmation"):
                ops.factory_reset(root, "yes", delete_backups=False)

    def test_semantic_versions_are_compared_numerically(self):
        self.assertLess(ops.semver("0.1.9"), ops.semver("0.1.10"))
        self.assertGreater(ops.semver("1.0.0"), ops.semver("0.9.99"))
        self.assertEqual(ops.semver("1.0.0"), ops.semver("1.0.0"))

    def test_manifest_rejects_wrong_product_architecture_and_appliance(self):
        manifest = {
            "schemaVersion": 1, "product": "WhereHouse", "version": "0.1.10",
            "channel": "stable", "architecture": "arm64", "minimumApplianceVersion": "0.1.0",
            "minimumCurrentVersion": "0.1.0", "minimumSchemaRevision": 13,
            "maximumSchemaRevision": 13, "migrationPolicy": "expand-contract",
            "validationScenario": "normal",
            "runtimeUrl": "https://releases.example/wherehouse-runtime-0.1.10.tar",
            "runtimeSha256": "a" * 64, "runtimeSize": 123, "publishedAt": "2026-09-03T00:00:00Z",
            "releaseNotes": "Safer updates", "requiresReboot": False,
            "signatureAlgorithm": "rsa-sha256",
        }
        self.assertEqual("0.1.10", ops.validate_manifest(manifest, "0.1.0")["version"])
        for field, value in (("product", "Other"), ("architecture", "amd64"),
                             ("channel", "beta"), ("version", "0.1.x")):
            invalid = dict(manifest, **{field: value})
            with self.assertRaises(RuntimeError):
                ops.validate_manifest(invalid, "0.1.0")
        with self.assertRaisesRegex(RuntimeError, "newer appliance"):
            ops.validate_manifest(dict(manifest, minimumApplianceVersion="2.0.0"), "1.0.0")
        with self.assertRaisesRegex(RuntimeError, "migration policy"):
            ops.validate_manifest(dict(manifest, migrationPolicy="destructive"), "1.0.0")
        with self.assertRaisesRegex(RuntimeError, "validation scenario"):
            ops.validate_manifest(dict(manifest, validationScenario="shell"), "1.0.0")
        with self.assertRaisesRegex(RuntimeError, "metadata must be complete"):
            ops.validate_manifest(dict(manifest, updaterVersion="1.0.0"), "1.0.0")

    def test_download_is_atomic_and_rejects_partial_content(self):
        class Response:
            headers = {"Content-Length": "3"}
            def __enter__(self): return self
            def __exit__(self, *_args): return None
            def read(self, _size=-1):
                data, self.data = getattr(self, "data", b"abc"), b""
                return data
        with tempfile.TemporaryDirectory() as directory, patch.object(
            ops.request, "urlopen", return_value=Response()
        ):
            target = Path(directory) / "runtime.tar"
            ops.download("https://example.test/runtime.tar", target, 3)
            self.assertEqual(b"abc", target.read_bytes())
            self.assertFalse((target.parent / ".runtime.tar.partial").exists())
            with self.assertRaisesRegex(RuntimeError, "does not match"):
                ops.download("https://example.test/runtime.tar", target, 4)

    def test_state_write_is_persistent_and_atomic(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ops.write_state(root, phase="downloading", progress=42)
            state = json.loads((root / "config/update-state.json").read_text())
            self.assertEqual("downloading", state["phase"])
            self.assertEqual(42, state["progress"])

    def test_update_policy_is_conservative_persistent_and_security_is_explicitly_paused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual("off", ops.read_update_policy(root)["policy"])
            saved = ops.write_update_policy(root, "security")
            self.assertFalse(saved["securityClassificationAvailable"])
            self.assertIn("paused", saved["message"])
            self.assertEqual("security", ops.read_update_policy(root)["policy"])
            with self.assertRaisesRegex(RuntimeError, "off, security, or all"):
                ops.write_update_policy(root, "nightly")

    def test_client_disconnect_does_not_escape_response_writer(self):
        connection = MagicMock()
        connection.sendall.side_effect = BrokenPipeError()
        ops.send_response(connection, {"ok": True, "status": {"phase": "checking"}})
        connection.sendall.assert_called_once()

    def test_accepted_operation_status_is_persisted_for_reconnect(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(ops.threading, "Thread") as thread:
            root = Path(directory)
            ops.start_update(root, root / "public.pem")
            first = ops.read_state(root)
            reconnected = ops.read_state(root)
            self.assertEqual(first["operationId"], reconnected["operationId"])
            self.assertEqual("checking", reconnected["phase"])
            self.assertIsNotNone(reconnected["acceptedAt"])
            thread.return_value.start.assert_called_once()

    def test_updater_is_staged_and_atomically_activated_for_next_service_start(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory); root = base / "data"; install = base / "opt"
            release_dir = root / "releases/1.2.0"; release_dir.mkdir(parents=True)
            source = base / "new-updater"
            source.write_text("#!/usr/bin/env python3\nprint('new')\n")
            with ops.tarfile.open(release_dir / "wherehouse-updater.tar", "w") as bundle:
                bundle.add(source, arcname="wherehouse-ops")
            target = install / "deploy/raspberry-pi/wherehouse-ops"
            target.parent.mkdir(parents=True); target.write_text("old")
            with patch.object(ops, "INSTALL_DIR", install):
                ops.activate_updater(root, "1.2.0", {"updaterVersion": "1.2.0"})
            self.assertIn("print('new')", target.read_text())
            self.assertEqual(0o755, target.stat().st_mode & 0o777)
            self.assertEqual("1.2.0", (root / "config/updater-version").read_text().strip())

    def test_manifest_discovery_rejects_unsupported_installed_schema(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            ops, "download"
        ), patch.object(ops, "verify_signature"):
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/appliance.env").write_text(
                "APPLIANCE_IMAGE_VERSION=1.0.0\nWHEREHOUSE_VERSION=1.0.0\n"
                "WHEREHOUSE_SCHEMA_REVISION=12\nWHEREHOUSE_UPDATE_MANIFEST_URL=https://example.test/release.json\n"
            )
            discovery = root / "releases/discovery"
            discovery.mkdir(parents=True)
            manifest = {
                "schemaVersion": 1, "product": "WhereHouse", "version": "1.1.0",
                "channel": "stable", "architecture": "arm64", "minimumApplianceVersion": "1.0.0",
                "minimumCurrentVersion": "1.0.0", "minimumSchemaRevision": 13,
                "maximumSchemaRevision": 13, "migrationPolicy": "expand-contract",
                "validationScenario": "normal", "runtimeUrl": "https://example.test/runtime.tar",
                "runtimeSha256": "a" * 64, "runtimeSize": 1,
                "publishedAt": "2026-09-04T00:00:00Z", "releaseNotes": "test",
                "requiresReboot": False, "signatureAlgorithm": "rsa-sha256",
            }
            (discovery / "release.json").write_text(json.dumps(manifest))
            with self.assertRaisesRegex(RuntimeError, "database schema"):
                ops.fetch_manifest(root, root / "public.pem")

    def test_signed_health_failure_drill_restores_previous_images_and_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            release_dir = root / "releases/1.1.0"
            release_dir.mkdir(parents=True)
            (release_dir / "wherehouse-runtime.tar").touch()
            (release_dir / "release.json").write_text(json.dumps({
                "validationScenario": "fail-health", "maximumSchemaRevision": 13
            }))
            (root / "config").mkdir()
            (root / "config/appliance.env").write_text(
                "APPLIANCE_IMAGE_VERSION=1.0.0\nWHEREHOUSE_VERSION=1.0.0\n"
            )
            completed = MagicMock()
            completed.stdout = "sha256:previous\n"
            with patch.object(ops, "validate_storage"), patch.object(
                ops.subprocess, "run", return_value=completed
            ) as run, patch.object(ops, "compose"), patch.object(ops, "verify_http_services"):
                with self.assertRaisesRegex(RuntimeError, "Previous containers were restored"):
                    ops.install_release(root, "1.1.0")
            state = ops.read_state(root)
            self.assertEqual("failed", state["phase"])
            self.assertTrue(state["rollbackPerformed"])
            self.assertEqual("1.0.0", ops.parse_env(root / "config/appliance.env")["WHEREHOUSE_VERSION"])
            tag_calls = [call for call in run.call_args_list if call.args[0][:2] == ["docker", "tag"]]
            self.assertEqual(4, len(tag_calls))

    def test_successful_update_reports_backup_and_preserves_appliance_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); release_dir = root / "releases/1.1.0"
            release_dir.mkdir(parents=True); (release_dir / "wherehouse-runtime.tar").touch()
            (release_dir / "release.json").write_text(json.dumps({
                "validationScenario": "normal", "maximumSchemaRevision": 13
            }))
            config = root / "config"; config.mkdir()
            (config / "appliance.env").write_text(
                "APPLIANCE_IMAGE_VERSION=1.0.0\nWHEREHOUSE_VERSION=1.0.0\n"
                "DROPBOX_CLIENT_ID=preserve-me\nPRIMARY_STORAGE_UUID=abcd-1234\n"
            )
            (config / "remote-admin-state.json").write_text('{"enabled": true}\n')
            completed = MagicMock(returncode=0, stdout="sha256:previous\n")
            with patch.object(ops, "validate_storage"), patch.object(
                ops.subprocess, "run", return_value=completed
            ), patch.object(ops, "compose", return_value=completed), patch.object(
                ops, "verify_http_services"
            ), patch.object(ops, "retain_releases"):
                ops.install_release(root, "1.1.0")
            state = ops.read_state(root)
            self.assertEqual("succeeded", state["backupStatus"])
            self.assertTrue(state["applianceHealthy"])
            values = ops.parse_env(config / "appliance.env")
            self.assertEqual("preserve-me", values["DROPBOX_CLIENT_ID"])
            self.assertEqual("abcd-1234", values["PRIMARY_STORAGE_UUID"])
            self.assertEqual('{"enabled": true}\n', (config / "remote-admin-state.json").read_text())


if __name__ == "__main__":
    unittest.main()
