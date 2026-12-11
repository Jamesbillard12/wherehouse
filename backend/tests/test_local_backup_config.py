import json
import shutil
import stat
from pathlib import Path

import pytest

from app.application.backups.errors import BackupDestinationUnavailable, BackupProviderError
from app.application.backups.status import destination_status
from app.infrastructure.backups.local import LocalBackupProvider
from app.infrastructure.backups.local_config import DESTINATION_MARKER, LocalDestinationStore


def test_local_destination_configuration_and_health(tmp_path: Path) -> None:
    destination = tmp_path / "mounted-storage"
    destination.mkdir()
    store = LocalDestinationStore(tmp_path / "private" / "local.json")

    configured = store.save(destination, "Backup SSD")

    assert configured.path == destination.resolve()
    assert configured.label == "Backup SSD"
    assert store.load() == configured
    assert LocalDestinationStore.validate(configured.path) > 0
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert configured.destination_id
    assert (destination / DESTINATION_MARKER).read_text().strip() == configured.destination_id
    assert store.save(destination, "Renamed backup SSD").destination_id == configured.destination_id


def test_local_destination_must_exist_and_be_mounted(tmp_path: Path) -> None:
    store = LocalDestinationStore(tmp_path / "local.json")
    with pytest.raises(BackupProviderError, match="missing or not mounted"):
        store.save(tmp_path / "missing", "Backup SSD")
    assert store.load() is None


def test_local_destination_requires_friendly_label(tmp_path: Path) -> None:
    destination = tmp_path / "storage"
    destination.mkdir()
    with pytest.raises(BackupProviderError, match="label"):
        LocalDestinationStore(tmp_path / "local.json").save(destination, " ")


def test_removed_or_wrong_drive_cannot_fall_back_to_directory(tmp_path: Path) -> None:
    destination = tmp_path / "mount"
    destination.mkdir()
    config = LocalDestinationStore(tmp_path / "config.json").save(destination, "Backup SSD")
    provider = LocalBackupProvider.from_config(config, tmp_path / "fallback")
    source = tmp_path / "source.whbackup"
    source.write_bytes(b"backup")
    provider.store(source, "existing.whbackup")
    removed = tmp_path / "removed"
    destination.rename(removed)
    destination.mkdir()
    fallback_file = destination / "existing.whbackup"
    fallback_file.write_bytes(b"unrelated")

    for marker in (None, "f" * 32):
        if marker:
            (destination / DESTINATION_MARKER).write_text(marker)
        for operation in (
            provider.list,
            lambda: provider.store(source, "new.whbackup"),
            lambda: provider.retrieve("existing.whbackup", tmp_path / "retrieved.whbackup"),
            lambda: provider.delete("existing.whbackup"),
        ):
            with pytest.raises(BackupDestinationUnavailable, match="Reconnect or re-register"):
                operation()
        assert provider.storage_capacity() is None
        assert fallback_file.read_bytes() == b"unrelated"
        assert not (destination / "new.whbackup").exists()
        status = destination_status(
            kind="local", provider_name="local", display_name="Backup SSD", management="cli",
            configured=True, provider=provider,
        )
        assert status.needs_attention and "Reconnect" in (status.message or "")
        assert str(destination) not in (status.message or "")

    destination.rename(tmp_path / "wrong")
    removed.rename(destination)
    assert [item.key for item in provider.list()] == ["existing.whbackup"]
    assert provider.retrieve("existing.whbackup", tmp_path / "recovered.whbackup").read_bytes() == b"backup"


def test_store_pins_the_verified_directory_if_mount_path_changes_mid_operation(tmp_path: Path, monkeypatch) -> None:
    destination = tmp_path / "mount"
    destination.mkdir()
    config = LocalDestinationStore(tmp_path / "config.json").save(destination, "Backup SSD")
    provider = LocalBackupProvider.from_config(config, destination)
    source = tmp_path / "source.whbackup"
    source.write_bytes(b"backup")
    moved = tmp_path / "old-directory"
    disk_usage = shutil.disk_usage

    def swap_and_check(directory):
        destination.rename(moved)
        destination.mkdir()
        return disk_usage(directory)

    monkeypatch.setattr(shutil, "disk_usage", swap_and_check)
    provider.store(source, "new.whbackup")
    assert (moved / "new.whbackup").read_bytes() == b"backup"
    assert not (destination / "new.whbackup").exists()


def test_legacy_configuration_requires_registration_without_discarding_backups(tmp_path: Path) -> None:
    destination = tmp_path / "mount"
    destination.mkdir()
    existing = destination / "original.whbackup"
    existing.write_bytes(b"keep")
    store = LocalDestinationStore(tmp_path / "config.json")
    store.path.write_text(json.dumps({"path": str(destination), "label": "Backup SSD"}))
    with pytest.raises(BackupDestinationUnavailable, match="Re-register"):
        LocalBackupProvider.from_config(store.load(), destination).list()
    configured = store.save(destination, "Backup SSD")
    assert [item.key for item in LocalBackupProvider.from_config(configured, destination).list()] == [existing.name]
    assert existing.read_bytes() == b"keep"


def test_marker_symlink_cannot_authorize_another_directory(tmp_path: Path) -> None:
    destination = tmp_path / "mount"
    destination.mkdir()
    config = LocalDestinationStore(tmp_path / "config.json").save(destination, "Backup SSD")
    marker = destination / DESTINATION_MARKER
    moved = tmp_path / "original-marker"
    marker.rename(moved)
    marker.symlink_to(moved)

    with pytest.raises(BackupDestinationUnavailable, match="Reconnect or re-register"):
        LocalBackupProvider.from_config(config, destination).list()
