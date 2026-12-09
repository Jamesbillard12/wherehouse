import os
import stat
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_storage_health import DRIVE_UUID
from test_wherehouse_ops import ops


class NasQuotaTests(unittest.TestCase):
    def setUp(self):
        self.mount = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.share = self.mount / "shares" / "Shared"
        self.share.mkdir(parents=True)
        self.state = {"projectQuotas": True, "filesystemUuid": DRIVE_UUID, "nas": {"enabled": False}}
        device_id = self.share.stat().st_dev
        self.fields = [0, 0, 0, 0, 0, bytes(8)]
        self.limits = ops.NasQuota()
        self.set_calls = 0
        self.enterContext(patch.object(ops, "STORAGE_MOUNT", self.mount))
        self.enterContext(patch.object(ops, "verify_primary_storage"))
        self.enterContext(patch.object(ops, "validate_nas_mount"))
        self.enterContext(patch.object(ops.os, "statvfs", return_value=SimpleNamespace(
            f_frsize=1024, f_blocks=100 * 1024**2, f_bavail=50 * 1024**2,
            f_files=50000, f_favail=30000,
        )))
        original_stat = Path.stat

        def device_stat(path, *args, **kwargs):
            if path == Path("/dev/disk/by-uuid") / DRIVE_UUID:
                return SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=device_id)
            return original_stat(path, *args, **kwargs)

        self.enterContext(patch.object(Path, "stat", device_stat))
        self.enterContext(patch.object(ops, "nas_quota_call", side_effect=self.quota_call))
        self.enterContext(patch.object(ops.fcntl, "ioctl", side_effect=self.share_attrs))

    def quota_call(self, device, command, record):
        self.assertEqual(device, Path("/dev/disk/by-uuid") / DRIVE_UUID)
        if command == 0x800008:
            self.assertEqual(record.valid, 5)
            self.limits.block_hard = record.block_hard
            self.limits.inode_hard = record.inode_hard
            self.set_calls += 1
        else:
            for name, _ in type(record)._fields_:
                setattr(record, name, getattr(self.limits, name))

    def share_attrs(self, fd, operation, buffer):
        self.assertEqual(os.fstat(fd).st_ino, self.share.stat().st_ino)
        form = struct.Struct("=IIIII8s")
        if operation == ops.NAS_FSSETXATTR:
            self.fields = list(form.unpack(buffer))
        return form.pack(*self.fields)

    def test_default_hard_limits_are_verified_and_report_kernel_usage(self):
        status = ops.nas_quota(self.mount, self.state, initialize=True)
        self.assertEqual(status["limitBytes"], 40 * ops.GIB)
        self.assertEqual(status["limitFiles"], 25000)
        self.assertEqual(self.fields[3], ops.NAS_PROJECT_ID)
        self.assertTrue(self.fields[0] & ops.NAS_PROJECT_INHERIT)
        self.limits.used_bytes = 5 * ops.GIB
        self.limits.used_inodes = 700
        self.assertEqual(ops.nas_quota(self.mount, self.state)["usedBytes"], 5 * ops.GIB)
        ops.nas_quota(self.mount, self.state, initialize=True)
        self.assertEqual(self.set_calls, 1)

    def test_cannot_raise_quota_into_the_reserve_but_can_reduce_it_below_usage(self):
        ops.nas_quota(self.mount, self.state, limit_gib=20)
        self.limits.used_bytes = 12 * ops.GIB
        with self.assertRaisesRegex(RuntimeError, "leaves room"):
            ops.nas_quota(self.mount, self.state, limit_gib=70)
        status = ops.nas_quota(self.mount, self.state, limit_gib=10)
        self.assertEqual(status["limitBytes"], 10 * ops.GIB)
        self.assertEqual(status["usedBytes"], 12 * ops.GIB)

    def test_never_retags_an_existing_nonempty_or_live_share(self):
        existing = self.share / "keep.txt"
        existing.write_text("existing content")
        with self.assertRaisesRegex(RuntimeError, "must be empty"):
            ops.nas_quota(self.mount, self.state, limit_gib=20)
        self.assertEqual(existing.read_text(), "existing content")
        self.state["nas"]["enabled"] = True
        with self.assertRaisesRegex(RuntimeError, "Disable Network Storage"):
            ops.nas_quota(self.mount, self.state, limit_gib=20)
        self.assertEqual(self.set_calls, 0)

    def test_legacy_export_cannot_claim_a_filesystem_quota(self):
        self.state.pop("projectQuotas")
        with self.assertRaisesRegex(RuntimeError, "prepared without project quotas"):
            ops.nas_quota(self.mount, self.state, limit_gib=20)
        self.assertEqual(self.set_calls, 0)
