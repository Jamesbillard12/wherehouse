from __future__ import annotations

import json
import zipfile
from errno import EDQUOT, ENOSPC
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.application.backups import capacity
from app.application.backups.artifact import DATABASE_NAME, create_artifact, verify_artifact
from app.application.backups.errors import (
    BackupCapacityError,
    BackupCompatibilityError,
    BackupIntegrityError,
    RestoreSafetyError,
)
from app.application.backups.service import BackupService
from app.services.image_storage import StoredImage


class FakeDatabase:
    restored: bytes | None = None

    def create_snapshot(self, destination: Path) -> None:
        destination.write_bytes(b"consistent postgres snapshot")

    def restore_snapshot(self, source: Path) -> None:
        self.restored = source.read_bytes()


class FakeMedia:
    def __init__(self) -> None:
        self.images = {"items/a.jpg": StoredImage(b"image", "image/jpeg")}

    def list_keys(self) -> list[str]:
        return list(self.images)

    def get(self, key: str) -> StoredImage | None:
        return self.images.get(key)

    def put(self, key: str, content: bytes, content_type: str) -> None:
        self.images[key] = StoredImage(content, content_type)


def rewrite_zip(source: Path, destination: Path, mutate) -> None:
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(destination, "w") as changed:
        for name in original.namelist():
            changed.writestr(name, mutate(name, original.read(name)))


def test_create_verify_and_restore_complete_artifact(tmp_path: Path) -> None:
    database = FakeDatabase()
    source_media = FakeMedia()
    artifact = create_artifact(
        tmp_path,
        database,
        source_media,
        "0013_workspace_model",
        "0.0.1",
        [{"id": "workspace-a", "type": "household"}],
    )

    verified = verify_artifact(artifact)
    target_media = FakeMedia()
    target_media.images.clear()
    restored = BackupService.restore(
        artifact, database, target_media, "0013_workspace_model", confirmed=True
    )

    assert verified.backup_id == restored.backup_id
    assert verified.media_count == 1
    assert verified.workspaces == (("workspace-a", "household"),)
    assert database.restored == b"consistent postgres snapshot"
    assert target_media.images["items/a.jpg"].content == b"image"
    with zipfile.ZipFile(artifact) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["format_version"] == 1
        assert manifest["scope"] == "full-instance"
        assert manifest["workspaces"] == [{"id": "workspace-a", "type": "household"}]
        assert manifest["excluded"] == [
            "user_sessions",
            "pairing_sessions",
            "devices",
            "runtime_secrets",
        ]


def test_restore_requires_confirmation_and_matching_schema(tmp_path: Path) -> None:
    artifact = create_artifact(tmp_path, FakeDatabase(), FakeMedia(), "0012", "0.0.1")
    with pytest.raises(RestoreSafetyError, match="confirmation"):
        BackupService.restore(artifact, FakeDatabase(), FakeMedia(), "0012", confirmed=False)
    with pytest.raises(RestoreSafetyError, match="incompatible"):
        BackupService.restore(artifact, FakeDatabase(), FakeMedia(), "future", confirmed=True)


@pytest.mark.parametrize("target", ["database/postgres.dump", "media/items/a.jpg", "manifest.json"])
def test_verification_rejects_changed_content(tmp_path: Path, target: str) -> None:
    artifact = create_artifact(tmp_path, FakeDatabase(), FakeMedia(), "0012", "0.0.1")
    corrupt = tmp_path / f"corrupt-{Path(target).name}.whbackup"
    rewrite_zip(
        artifact, corrupt, lambda name, content: content + b"changed" if name == target else content
    )
    with pytest.raises(BackupIntegrityError):
        verify_artifact(corrupt)


def test_verification_rejects_missing_file_and_truncated_archive(tmp_path: Path) -> None:
    artifact = create_artifact(tmp_path, FakeDatabase(), FakeMedia(), "0012", "0.0.1")
    missing = tmp_path / "missing.whbackup"
    with zipfile.ZipFile(artifact) as original, zipfile.ZipFile(missing, "w") as changed:
        for name in original.namelist():
            if name != "database/postgres.dump":
                changed.writestr(name, original.read(name))
    with pytest.raises(BackupIntegrityError):
        verify_artifact(missing)
    truncated = tmp_path / "truncated.whbackup"
    truncated.write_bytes(artifact.read_bytes()[:50])
    with pytest.raises(BackupIntegrityError):
        verify_artifact(truncated)


def test_verification_rejects_future_version(tmp_path: Path) -> None:
    artifact = create_artifact(tmp_path, FakeDatabase(), FakeMedia(), "0012", "0.0.1")
    future = tmp_path / "future.whbackup"

    def mutate(name: str, content: bytes) -> bytes:
        if name == "manifest.json":
            value = json.loads(content)
            value["format_version"] = 2
            return json.dumps(value).encode()
        return content

    rewrite_zip(artifact, future, mutate)
    with pytest.raises(BackupCompatibilityError):
        verify_artifact(future)


def test_missing_media_fails_creation_without_final_artifact(tmp_path: Path) -> None:
    media = FakeMedia()
    media.get = lambda _key: None  # type: ignore[method-assign]
    with pytest.raises(BackupIntegrityError, match="disappeared"):
        create_artifact(tmp_path, FakeDatabase(), media, "0012", "0.0.1")
    assert not list(tmp_path.glob("*.whbackup"))


def test_database_failure_leaves_no_artifact(tmp_path: Path) -> None:
    class FailedDatabase(FakeDatabase):
        def create_snapshot(self, destination: Path) -> None:
            raise RuntimeError("pg_dump failed")

    with pytest.raises(RuntimeError, match="pg_dump failed"):
        create_artifact(tmp_path, FailedDatabase(), FakeMedia(), "0012", "0.0.1")
    assert not list(tmp_path.iterdir())


def test_backup_uses_configured_staging_for_the_database_dump(tmp_path: Path) -> None:
    class StagedDatabase(FakeDatabase):
        def create_snapshot(self, destination: Path) -> None:
            assert destination.parents[2] == tmp_path
            super().create_snapshot(destination)

    artifact = create_artifact(tmp_path, StagedDatabase(), FakeMedia(), "0012", "dev")
    assert list(tmp_path.iterdir()) == [artifact]


def test_backup_checks_capacity_before_creating_snapshot(tmp_path: Path, monkeypatch) -> None:
    class UnusedDatabase(FakeDatabase):
        def create_snapshot(self, destination: Path) -> None:
            pytest.fail("Snapshot started with insufficient space")

    monkeypatch.setattr(capacity, "disk_usage", lambda _: SimpleNamespace(free=0))
    with pytest.raises(BackupCapacityError, match="Backup creation needs"):
        create_artifact(tmp_path, UnusedDatabase(), FakeMedia(), "0012", "dev")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("errno", [ENOSPC, EDQUOT])
def test_backup_cleans_partial_snapshot_on_capacity_error(tmp_path: Path, errno: int) -> None:
    class DiskFullDatabase(FakeDatabase):
        def create_snapshot(self, destination: Path) -> None:
            super().create_snapshot(destination)
            raise OSError(errno, "simulated disk write failure")

    with pytest.raises(BackupCapacityError, match="ran out of space or exceeded a filesystem quota"):
        create_artifact(tmp_path, DiskFullDatabase(), FakeMedia(), "0012", "dev")
    assert not list(tmp_path.iterdir())


def test_backup_cleans_partial_archive_on_capacity_error(tmp_path: Path, monkeypatch) -> None:
    write = zipfile.ZipFile.write

    def write_then_fail(archive, path, name):
        write(archive, path, name)
        raise OSError(ENOSPC, "simulated archive write failure")

    monkeypatch.setattr(zipfile.ZipFile, "write", write_then_fail)
    with pytest.raises(BackupCapacityError, match="ran out of space"):
        create_artifact(tmp_path, FakeDatabase(), FakeMedia(), "0012", "dev")
    assert not list(tmp_path.iterdir())


def test_restore_checks_expanded_size_before_touching_the_targets(tmp_path: Path, monkeypatch) -> None:
    source_media = FakeMedia()
    source_media.put("items/large.jpg", b"x" * (2 * 1024**2), "image/jpeg")
    artifact = create_artifact(tmp_path, FakeDatabase(), source_media, "0012", "dev")
    database = FakeDatabase()
    target_media = FakeMedia()
    target_media.images.clear()
    free_bytes = capacity.WORKSPACE_RESERVE + artifact.stat().st_size
    monkeypatch.setattr(capacity, "disk_usage", lambda _: SimpleNamespace(free=free_bytes))

    with pytest.raises(BackupCapacityError, match="Restore extraction needs"):
        BackupService.restore(artifact, database, target_media, "0012", confirmed=True, scratch=tmp_path)

    assert database.restored is None
    assert target_media.images == {}
    assert list(tmp_path.iterdir()) == [artifact]


def test_verifier_streams_database_and_media(tmp_path: Path, monkeypatch) -> None:
    artifact = create_artifact(tmp_path, FakeDatabase(), FakeMedia(), "0012", "dev")
    read = zipfile.ZipFile.read

    def read_metadata_only(self, name, *args, **kwargs):
        assert name not in {DATABASE_NAME, "media/items/a.jpg"}
        return read(self, name, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "read", read_metadata_only)
    assert verify_artifact(artifact).media_count == 1


def test_restore_options_require_a_receipt_for_this_appliance_and_schema(tmp_path: Path) -> None:
    from app.application.backups.restore import RestoreReceipts
    from app.infrastructure.backups import LocalBackupProvider

    artifact = create_artifact(tmp_path, FakeDatabase(), FakeMedia(), "0013", "dev")
    provider = LocalBackupProvider(tmp_path)
    receipts = RestoreReceipts(tmp_path / "config")
    assert receipts.list(provider, "0013") == []

    receipts.record(artifact, database_bytes=1024)
    assert receipts.list(provider, "0012") == []
    assert [option["key"] for option in receipts.list(provider, "0013")] == [artifact.name]
    expected = verify_artifact(artifact).backup_id
    assert receipts.retrieve(provider, artifact.name, tmp_path / "download.whbackup", "0013") == expected

    original = artifact.read_bytes()
    artifact.write_bytes(bytes([original[0] ^ 1]) + original[1:])
    with pytest.raises(RestoreSafetyError, match="does not match"):
        receipts.retrieve(provider, artifact.name, tmp_path / "download.whbackup", "0013")


def test_restore_cannot_retrieve_backup_from_another_appliance(tmp_path: Path) -> None:
    from app.application.backups.restore import RestoreReceipts
    from app.infrastructure.backups import LocalBackupProvider

    artifact = create_artifact(tmp_path, FakeDatabase(), FakeMedia(), "0013", "dev")
    with pytest.raises(RestoreSafetyError, match="no compatible receipt"):
        RestoreReceipts(tmp_path / "config").retrieve(
            LocalBackupProvider(tmp_path), artifact.name, tmp_path / "download.whbackup", "0013",
        )
