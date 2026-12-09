import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from test_wherehouse_ops import ops


class BackupScheduleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.settings = {
            "frequency": "daily",
            "time": "02:00",
            "timeZone": "America/Los_Angeles",
            "weekday": 6,
            "destinations": ["local"],
        }

    def test_wall_clock_schedule_handles_dst_and_weekly_days(self):
        now = datetime(2026, 3, 7, 23, tzinfo=timezone.utc)
        # 02:00 on Sunday does not exist. The first occurrence is after the DST jump.
        self.assertEqual(ops.next_backup_run(self.settings, now), datetime(2026, 3, 8, 10, tzinfo=timezone.utc))
        weekly = {**self.settings, "frequency": "weekly", "weekday": 1}
        self.assertEqual(ops.next_backup_run(weekly, now), datetime(2026, 3, 10, 9, tzinfo=timezone.utc))

    def test_late_run_is_claimed_once_with_the_app_available_during_upload(self):
        settings = ops.save_backup_schedule(self.root, self.settings)
        self.assertIsNotNone(settings["nextRunAt"])
        self.assertEqual(settings["retentionCount"], 7)
        settings = ops.save_backup_schedule(self.root, {**self.settings, "retentionCount": 3})
        self.assertEqual(settings["retentionCount"], 3)
        schedule = ops.read_backup_schedule(self.root)
        schedule["nextRunAt"] = "2020-01-01T02:00:00+00:00"
        ops.write_backup_schedule(self.root, schedule)
        order = []

        def compose(_root, *args):
            order.append(args[0])

        def worker(command):
            if command[-1] == "scheduled-snapshot":
                order.append("scheduled-snapshot")
                return {"key": "wherehouse-scheduled-test.whbackup"}
            self.assertEqual(command[-5:], ["scheduled-publish", "wherehouse-scheduled-test.whbackup", "local", "--keep", "3"])
            order.append("scheduled-publish")
            return {"local": {"verified": True, "message": None}}

        with patch.object(ops, "validate_storage"), patch.object(ops, "backup_api_ready", return_value=True),              patch.object(ops, "compose", side_effect=compose), patch.object(ops, "_json_command", side_effect=worker):
            ops.run_backup_schedule_task(self.root)
            ops.run_backup_schedule_task(self.root)

        self.assertEqual(order, ["stop", "scheduled-snapshot", "start", "scheduled-publish"])
        status = ops.backup_schedule_status(self.root)
        self.assertEqual(status["phase"], "idle")
        self.assertIsNotNone(status["results"]["local"]["lastSuccessfulAt"])
        self.assertGreater(status["nextRunAt"], status["lastRunAt"])
        self.assertEqual(ops.save_backup_schedule(self.root, self.settings)["retentionCount"], 3)

    def test_invalid_retention_is_rejected(self):
        for value in (0, 31, "3", True, None):
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, "valid backup schedule"):
                ops.save_backup_schedule(self.root, {**self.settings, "retentionCount": value})

    def test_changed_dropbox_connection_pauses_upload_until_explicitly_saved(self):
        settings = {**self.settings, "destinations": ["dropbox"]}
        with self.assertRaisesRegex(RuntimeError, "Connect Dropbox"):
            ops.save_backup_schedule(self.root, settings)
        credential = self.root / "config" / "dropbox-backup-credentials.json"
        credential.write_text("original")
        self.assertFalse(ops.save_backup_schedule(self.root, settings)["dropboxNeedsApproval"])
        credential.write_text("replacement")
        schedule = ops.read_backup_schedule(self.root)
        schedule["nextRunAt"] = "2020-01-01T02:00:00+00:00"
        ops.write_backup_schedule(self.root, schedule)
        with patch.object(ops, "validate_storage"), patch.object(ops, "backup_api_ready", return_value=True),              patch.object(ops, "compose") as compose:
            ops.run_backup_schedule_task(self.root)
        status = ops.backup_schedule_status(self.root)
        self.assertTrue(status["dropboxNeedsApproval"])
        self.assertNotIn("dropboxConnection", status)
        self.assertIn("Approve", status["results"]["dropbox"]["message"])
        compose.assert_not_called()
        self.assertFalse(ops.save_backup_schedule(self.root, settings)["dropboxNeedsApproval"])

    def test_waits_for_api_after_startup_without_consuming_the_due_run(self):
        ops.save_backup_schedule(self.root, self.settings)
        schedule = ops.read_backup_schedule(self.root)
        schedule["nextRunAt"] = "2020-01-01T02:00:00+00:00"
        ops.write_backup_schedule(self.root, schedule)
        with patch.object(ops, "validate_storage"), patch.object(ops, "backup_api_ready", return_value=False),              patch.object(ops, "compose") as compose:
            ops.run_backup_schedule_task(self.root)
        self.assertEqual(ops.read_backup_schedule(self.root), schedule)
        compose.assert_not_called()
