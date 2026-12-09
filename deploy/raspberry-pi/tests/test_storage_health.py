import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_wherehouse_ops import ops


DRIVE_UUID = "7c574844-f60a-49ef-a208-78d453504b63"


class StorageHealthTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        state = ops.read_storage_state(self.root)
        state.update(primary="external", filesystemUuid=DRIVE_UUID)
        ops.write_storage_state(self.root, state)
        self.enterContext(patch.object(ops, "list_storage_devices", return_value=[]))
        self.mount = self.enterContext(patch.object(ops.subprocess, "run"))
        self.mount.return_value.stdout = f"{DRIVE_UUID} /application\n"
        self.statvfs = self.enterContext(patch.object(ops.os, "statvfs", return_value=SimpleNamespace(f_flag=0)))
        self.usage = self.enterContext(patch.object(
            ops.shutil, "disk_usage",
            return_value=SimpleNamespace(total=10 * 1024**3, used=5 * 1024**3, free=5 * 1024**3),
        ))

    def test_storage_status_hides_fallback_capacity_and_recovers_on_reconnect(self):
        self.mount.side_effect = subprocess.CalledProcessError(1, ["findmnt"])
        status = ops.appliance_status(self.root)
        self.assertEqual(status["phase"], "unavailable")
        self.assertIn("Reconnect", status["message"])
        self.assertIsNone(status["usage"])
        self.usage.assert_not_called()
        self.mount.side_effect = None
        self.assertEqual(ops.appliance_status(self.root)["phase"], "healthy")

    def test_boot_and_status_reject_wrong_drive_or_wrong_bind(self):
        for result in ("3c574844-f60a-49ef-a208-78d453504b63 /application", f"{DRIVE_UUID} /backups"):
            with self.subTest(result=result):
                self.mount.return_value.stdout = result
                self.assertEqual(ops.appliance_status(self.root)["phase"], "unavailable")
                with self.assertRaisesRegex(RuntimeError, "not mounted at the WhereHouse data directory"):
                    ops.validate_storage(self.root)
        self.usage.assert_not_called()

    def test_read_only_storage_is_unavailable(self):
        self.statvfs.return_value.f_flag = ops.os.ST_RDONLY
        self.assertIn("read-only", ops.appliance_status(self.root)["message"])
        self.usage.assert_not_called()

    def test_storage_pressure_reads_current_capacity_and_recovers_after_freeing_space(self):
        for available, phase in ((0, "critical"), (1024**3, "low_space"), (5 * 1024**3, "healthy")):
            with self.subTest(phase=phase):
                self.usage.return_value.free = available
                status = ops.appliance_status(self.root)
                self.assertEqual(status["phase"], phase)
                self.assertEqual(status["usage"]["freeBytes"], available)
        self.assertEqual(ops.read_storage_state(self.root)["phase"], "healthy")
