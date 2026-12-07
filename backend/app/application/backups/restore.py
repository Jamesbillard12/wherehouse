from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

from app.application.backups.artifact import verify_artifact
from app.application.backups.errors import RestoreSafetyError
from app.application.backups.ports import BackupProvider
from app.application.system.status import ensure_operation_space

BACKUP_KEY_PATTERN = r"wherehouse-(?:scheduled-)?[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}\.whbackup"
CONFIRM_RESTORE = "RESTORE BACKUP"
RESTORE_DISK_RESERVE = 512 * 1024 * 1024


def require_backup_key(key: str) -> None:
    if not re.fullmatch(BACKUP_KEY_PATTERN, key):
        raise RestoreSafetyError("Invalid backup selection")


class RestoreReceipts:
    """Remember archives created by this appliance independently of backup storage."""

    def __init__(self, config: Path) -> None:
        self.directory = config / "restore-receipts"

    def record(self, artifact: Path, database_bytes: int) -> None:
        require_backup_key(artifact.name)
        verified = verify_artifact(artifact)
        with artifact.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        with zipfile.ZipFile(artifact) as archive:
            extracted_bytes = sum(member.file_size for member in archive.infolist())
            media_bytes = sum(
                member.file_size for member in archive.infolist() if member.filename.startswith("media/")
            )
        receipt = {
            "sha256": digest,
            "backup_id": verified.backup_id,
            "created_at": verified.created_at.isoformat(),
            "schema_revision": verified.schema_revision,
            "size": artifact.stat().st_size,
            # Allow for the downloaded archive, extraction, media staging, and PostgreSQL/WAL.
            "workspace_bytes": extracted_bytes + 2 * media_bytes + 2 * database_bytes,
        }
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.directory, mode="w", delete=False) as handle:
            temporary = Path(handle.name)
            try:
                json.dump(receipt, handle)
                handle.flush()
                os.fsync(handle.fileno())
                os.replace(temporary, self.directory / artifact.name)
                descriptor = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
            finally:
                temporary.unlink(missing_ok=True)

    def read(self, key: str) -> dict | None:
        require_backup_key(key)
        path = self.directory / key
        try:
            return json.loads(path.read_text())
        except FileNotFoundError:
            return None

    def list(self, provider: BackupProvider, schema_revision: str) -> list[dict]:
        results = []
        for backup in provider.list():
            if not re.fullmatch(BACKUP_KEY_PATTERN, backup.key):
                continue
            receipt = self.read(backup.key)
            if receipt and receipt["schema_revision"] == schema_revision and receipt["size"] == backup.size:
                results.append({"key": backup.key, "created_at": receipt["created_at"], "size": backup.size})
        return results

    def retrieve(
        self, provider: BackupProvider, key: str, destination: Path, schema_revision: str
    ) -> str:
        receipt = self.read(key)
        if not receipt or receipt["schema_revision"] != schema_revision:
            raise RestoreSafetyError("This appliance has no compatible receipt for that backup")
        available = next((backup for backup in provider.list() if backup.key == key), None)
        if not available or available.size != receipt["size"]:
            raise RestoreSafetyError("The selected backup is missing or has changed")
        ensure_operation_space(destination.parent, receipt["size"] + receipt["workspace_bytes"] + RESTORE_DISK_RESERVE)
        archive = provider.retrieve(key, destination)
        with archive.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if digest != receipt["sha256"]:
            raise RestoreSafetyError("The archive does not match the original backup")
        return receipt["backup_id"]
