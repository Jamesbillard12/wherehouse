from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from app.application.backups.artifact import (
    DATABASE_NAME,
    extract_verified,
    sha256_file,
    verify_artifact,
)
from app.application.backups.errors import (
    BackupIntegrityError,
    BackupProviderError,
    RestoreSafetyError,
)
from app.application.backups.models import SCHEDULED_BACKUP_PREFIX, StoredBackup, VerifiedBackup
from app.application.backups.ports import BackupProvider, DatabaseBackup, MediaRepository


class BackupService:
    def __init__(self, provider: BackupProvider) -> None:
        self.provider = provider

    def store(self, artifact: Path) -> StoredBackup:
        verify_artifact(artifact)
        return self.provider.store(artifact, artifact.name)

    def list(self) -> list[StoredBackup]:
        return self.provider.list()

    def retrieve(self, key: str, destination: Path) -> VerifiedBackup:
        artifact = self.provider.retrieve(key, destination)
        return verify_artifact(artifact)

    def delete(self, key: str) -> None:
        self.provider.delete(key)

    def prune(self, keep_last: int) -> list[str]:
        if keep_last < 1:
            raise ValueError("keep_last must be at least 1")
        backups = self.provider.list()
        deleted: list[str] = []
        for backup in backups[keep_last:]:
            self.provider.delete(backup.key)
            deleted.append(backup.key)
        return deleted

    def store_scheduled(self, artifact: Path) -> StoredBackup:
        if not artifact.name.startswith(SCHEDULED_BACKUP_PREFIX):
            raise ValueError("Expected a scheduled backup")
        return self.store_verified(artifact)

    def store_verified(self, artifact: Path) -> StoredBackup:
        expected = verify_artifact(artifact)
        checksum = sha256_file(artifact)
        required = artifact.stat().st_size + 512 * 1024**2
        if shutil.disk_usage(artifact.parent).free < required:
            raise BackupProviderError("Free up primary storage before verifying a backup copy.")
        stored = self.provider.store(artifact, artifact.name)
        if shutil.disk_usage(artifact.parent).free < required:
            raise BackupProviderError("The backup was stored, but there is too little free space to verify it.")
        with tempfile.TemporaryDirectory(prefix="wherehouse-check-backup-", dir=artifact.parent) as directory:
            restored = self.retrieve(stored.key, Path(directory) / artifact.name)
            if restored.backup_id != expected.backup_id or sha256_file(restored.artifact) != checksum:
                raise BackupIntegrityError("The backup destination returned a different archive")
        return stored

    def prune_scheduled(self, verified_key: str, verified_keys: set[str], keep_last: int = 7) -> None:
        if not verified_key.startswith(SCHEDULED_BACKUP_PREFIX) or keep_last < 1:
            raise ValueError("Scheduled retention must retain the verified backup")
        scheduled = [
            backup.key for backup in self.list()
            if backup.key in verified_keys and backup.key.startswith(SCHEDULED_BACKUP_PREFIX)
        ]
        if verified_key not in scheduled:
            raise BackupIntegrityError("The verified backup is missing; scheduled retention was skipped")
        previous = [key for key in scheduled if key != verified_key]
        for key in previous[keep_last - 1:]:
            self.delete(key)

    @staticmethod
    def restore(
        artifact: Path,
        database: DatabaseBackup,
        media: MediaRepository,
        expected_schema_revision: str,
        confirmed: bool,
        *,
        scratch: Path | None = None,
    ) -> VerifiedBackup:
        if not confirmed:
            raise RestoreSafetyError("Restore requires explicit confirmation")
        verified = verify_artifact(artifact)
        if verified.schema_revision != expected_schema_revision:
            raise RestoreSafetyError(
                f"Backup schema {verified.schema_revision} is incompatible with required schema {expected_schema_revision}"
            )
        with tempfile.TemporaryDirectory(prefix="wherehouse-restore-", dir=scratch) as raw_workspace:
            workspace = Path(raw_workspace) / "contents"
            manifest = extract_verified(artifact, workspace)
            staged_media = Path(raw_workspace) / "media"
            source_media = workspace / "media"
            if source_media.exists():
                shutil.copytree(source_media, staged_media)
            database.restore_snapshot(workspace / DATABASE_NAME)
            for item in manifest.get("media", []):
                source = staged_media / item["key"]
                media.put(item["key"], source.read_bytes(), item["content_type"])
        return verified


def read_manifest(artifact: Path) -> dict:
    import zipfile

    verify_artifact(artifact)
    with zipfile.ZipFile(artifact) as archive:
        return json.loads(archive.read("manifest.json"))
