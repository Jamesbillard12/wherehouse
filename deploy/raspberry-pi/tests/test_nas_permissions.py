import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_wherehouse_ops import ops


class NasPermissionsTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "private"
        self.mount = base / "external"
        self.mount.mkdir(mode=0o755)
        self.config = base / "smb.conf"
        self.parent = self.mount / "shares"
        self.share = self.parent / "Shared"
        self.application = self.mount / "application"
        self.backups = self.mount / "backups"
        for directory in (self.application, self.application / "postgres", self.backups):
            directory.mkdir(mode=0o700)
        self.protected = {
            path: path.stat() for path in (self.mount, self.application, self.application / "postgres", self.backups)
        }
        self.account = ops.pwd.struct_passwd(("nas-user", "x", 508, 509, "", "/", "/usr/sbin/nologin"))
        self.state = ops.read_storage_state(self.root)
        self.state.update(primary="external", filesystemUuid="7c574844-f60a-49ef-a208-78d453504b63")
        ops.write_storage_state(self.root, self.state)
        self.owners = {}
        self.commands = []
        self.probe_fails = False
        self.enterContext(patch.object(ops, "STORAGE_MOUNT", self.mount))
        self.enterContext(patch.object(ops, "NAS_CONFIG", self.config))
        self.lookup = self.enterContext(patch.object(ops.pwd, "getpwnam", return_value=self.account))
        self.enterContext(patch.object(ops.os, "fchown", side_effect=self.record_owner))
        self.enterContext(patch.object(ops.subprocess, "run", side_effect=self.run_command))

    def record_owner(self, descriptor, uid, gid):
        self.owners[os.fstat(descriptor).st_ino] = (uid, gid)

    def run_command(self, command, **kwargs):
        self.commands.append(command[0])
        if command[0] == "runuser":
            self.assertEqual(command[1:4], ["-u", "nas-user", "--"])
            self.assertEqual(command[-1], str(self.share))
            self.assertTrue(kwargs["check"])
            self.assert_permissions()
            if self.probe_fails:
                raise subprocess.CalledProcessError(1, command)
        suffix = " /application" if "UUID,FSROOT" in command else ""
        return subprocess.CompletedProcess(command, 0, stdout=f"7c574844-f60a-49ef-a208-78d453504b63{suffix}\n")

    def assert_permissions(self):
        self.assertEqual(stat.S_IMODE(self.parent.stat().st_mode), 0o710)
        self.assertEqual(self.owners[self.parent.stat().st_ino], (0, self.account.pw_gid))
        self.assertEqual(self.owners[self.share.stat().st_ino], (self.account.pw_uid, self.account.pw_gid))
        for path, original in self.protected.items():
            self.assertNotIn(original.st_ino, self.owners)
            self.assertEqual(path.stat().st_mode, original.st_mode)

    def existing_share(self):
        self.parent.mkdir(mode=0o750)
        self.share.mkdir(mode=0o750)
        self.owners[self.parent.stat().st_ino] = (0, 0)
        self.config.write_text("existing Samba config\n")
        self.state["nas"] = {"enabled": True, "share": "Shared", "username": "nas-user"}
        ops.write_storage_state(self.root, self.state)
        existing_file = self.share / "existing.txt"
        existing_file.write_text("existing data")
        return existing_file

    def test_fresh_setup_verifies_access_before_enabling_samba(self):
        self.lookup.side_effect = [KeyError("nas-user"), self.account]
        state = ops.configure_nas(self.root, True, "nas-user", "samba-test-password")
        self.assertTrue(state["nas"]["enabled"])
        self.assertEqual(stat.S_IMODE(self.share.stat().st_mode), 0o750)
        self.assertIn("valid users = nas-user", self.config.read_text())
        self.assertEqual(self.commands, ["findmnt", "useradd", "runuser", "smbpasswd", "testparm", "systemctl"])

    def test_repair_changes_root_owned_parent_group_and_preserves_files_and_credentials(self):
        existing = self.existing_share()
        original = existing.stat()
        ops.repair_nas_permissions(self.root)
        self.assert_permissions()
        self.assertEqual(existing.read_text(), "existing data")
        self.assertEqual(existing.stat().st_mode, original.st_mode)
        self.assertNotIn(original.st_ino, self.owners)
        self.assertEqual(self.config.read_text(), "existing Samba config\n")
        self.assertEqual(ops.read_storage_state(self.root), self.state)
        self.assertEqual(self.commands, ["findmnt", "runuser"])

    def test_repair_can_run_twice_without_reconfiguring_samba(self):
        existing = self.existing_share()
        ops.repair_nas_permissions(self.root)
        ops.repair_nas_permissions(self.root)
        self.assert_permissions()
        self.assertEqual(list(self.share.iterdir()), [existing])
        self.assertEqual(ops.read_storage_state(self.root), self.state)
        self.assertEqual(self.commands, ["findmnt", "runuser"] * 2)

    def test_failed_probe_leaves_fresh_setup_disabled(self):
        self.probe_fails = True
        with self.assertRaisesRegex(RuntimeError, "could not traverse the share parent and read and write Shared"):
            ops.configure_nas(self.root, True, "nas-user", "samba-test-password")
        self.assertFalse(ops.read_storage_state(self.root)["nas"]["enabled"])
        self.assertFalse(self.config.exists())
        self.assertEqual(self.commands, ["findmnt", "runuser"])

    def test_failed_repair_marks_share_unavailable_and_success_clears_error(self):
        self.existing_share()
        self.probe_fails = True
        with self.assertRaisesRegex(RuntimeError, "could not traverse the share parent"):
            ops.repair_nas_permissions(self.root)
        with patch.object(ops, "list_storage_devices", return_value=[]):
            nas = ops.appliance_status(self.root)["nas"]
        self.assertFalse(nas["available"])
        self.assertIn("read and write Shared", nas["permissionError"])
        self.probe_fails = False
        ops.repair_nas_permissions(self.root)
        self.assertEqual(ops.read_storage_state(self.root), self.state)

    def test_repair_refuses_a_share_parent_symlink_to_private_storage(self):
        self.existing_share()
        self.share.joinpath("existing.txt").unlink()
        self.share.rmdir()
        self.parent.rmdir()
        self.parent.symlink_to(self.application, target_is_directory=True)
        original_owners = dict(self.owners)
        with self.assertRaisesRegex(RuntimeError, "Could not set permissions"):
            ops.repair_nas_permissions(self.root)
        self.assertEqual(self.owners, original_owners)
        self.assertEqual(self.commands, ["findmnt"])
