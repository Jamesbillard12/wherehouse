import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_wherehouse_ops import ops


class BackupRestoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "config").mkdir()
        (self.root / "uploads").mkdir()
        (self.root / "uploads/original.jpg").write_bytes(b"original")
        self.env = self.root / "config/appliance.env"
        self.env.write_text("POSTGRES_DB=wherehouse\nPOSTGRES_USER=wherehouse\n")
        self.payload = {
            "provider": "local",
            "key": "wherehouse-20261206T040000Z-abcdef12.whbackup",
            "confirmation": "RESTORE BACKUP",
            "operation_id": "a" * 32,
        }
        self.work = ops.restore_work(self.root, self.payload["operation_id"])

    def fake_compose(self, _root, *args):
        if args[0] == "run":
            (self.work / "candidate-media/restored.jpg").write_bytes(b"restored")

    def run_worker(self, *, compose_side_effect=None, ready_side_effect=None):
        with patch.object(ops, "validate_storage"), patch.object(ops, "verify_appliance_data_mounts"), \
             patch.object(ops.os, "sync"), patch.object(ops, "compose", side_effect=compose_side_effect or self.fake_compose) as compose, \
             patch.object(ops, "restore_compose_ready", side_effect=ready_side_effect):
            status, worker = ops.schedule_restore(self.root, self.payload)
            self.assertEqual(status["phase"], "preparing")
            self.assertIsNone(ops.schedule_restore(self.root, self.payload)[1])
            worker.run()
            return compose

    def test_restore_keeps_original_until_candidate_is_ready(self):
        compose = self.run_worker()
        self.assertEqual(ops.restore_status(self.root)["phase"], "completed")
        self.assertEqual(ops.parse_env(self.env)["POSTGRES_DB"], "wherehouse_restore_" + "a" * 32)
        self.assertEqual((self.root / "uploads/restored.jpg").read_bytes(), b"restored")
        self.assertEqual((self.work / "previous-media/original.jpg").read_bytes(), b"original")
        self.assertEqual([call.args[1] for call in compose.call_args_list], ["exec", "run", "stop"])
        self.assertNotIn("previousDatabase", ops.restore_status(self.root))

    def test_preparation_failure_does_not_stop_the_live_appliance(self):
        def fail_stage(_root, *args):
            if args[0] == "run":
                raise subprocess.CalledProcessError(1, args)

        compose = self.run_worker(compose_side_effect=fail_stage)
        self.assertEqual(ops.restore_status(self.root)["phase"], "failed")
        self.assertEqual(ops.parse_env(self.env)["POSTGRES_DB"], "wherehouse")
        self.assertEqual((self.root / "uploads/original.jpg").read_bytes(), b"original")
        self.assertFalse(any(call.args[1] == "stop" for call in compose.call_args_list))

    def test_failed_health_check_rolls_back_database_and_images(self):
        self.run_worker(ready_side_effect=[RuntimeError("unhealthy"), None])
        self.assertEqual(ops.restore_status(self.root)["phase"], "failed")
        self.assertEqual(ops.parse_env(self.env)["POSTGRES_DB"], "wherehouse")
        self.assertEqual((self.root / "uploads/original.jpg").read_bytes(), b"original")
        self.assertEqual((self.work / "failed-media/restored.jpg").read_bytes(), b"restored")

    def test_restart_recovers_if_interrupted_between_media_moves(self):
        self.work.mkdir(parents=True)
        state = {"operationId": self.payload["operation_id"], "previousDatabase": "wherehouse"}
        ops.write_restore_state(self.root, state, "activating", "Switching")
        (self.root / "uploads").rename(self.work / "previous-media")
        with patch.object(ops, "validate_storage"), patch.object(ops, "compose"), \
             patch.object(ops, "restore_compose_ready"):
            ops.recover_interrupted_restore(self.root)
        self.assertEqual(ops.restore_status(self.root)["phase"], "failed")
        self.assertTrue((self.root / "uploads/original.jpg").exists())

    def test_unvalidated_host_arguments_are_rejected(self):
        for field, invalid in (
            ("key", "../not-a-backup"), ("operation_id", "../escape"), ("confirmation", "")
        ):
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "Invalid restore"):
                ops.schedule_restore(self.root, {**self.payload, field: invalid})
