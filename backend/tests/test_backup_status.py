import os
from datetime import UTC, datetime

from app.application.backups.errors import BackupProviderError
from app.application.backups.models import StoredBackup
from app.application.backups.status import destination_status, summarize
from app.infrastructure.backups import LocalBackupProvider
from app.schemas.backups import BackupDestinationStatusRead


class Provider:
    def __init__(self, items=None, error: Exception | None = None) -> None:
        self.items = items or []
        self.error = error

    def list(self):
        if self.error:
            raise self.error
        return self.items


def test_provider_neutral_status_and_summary() -> None:
    last = datetime(2026, 9, 2, 21, 14, tzinfo=UTC)
    remote = destination_status(
        kind="remote",
        provider_name="dropbox",
        display_name="Dropbox",
        management="web",
        configured=True,
        provider=Provider([StoredBackup("one.whbackup", 10, last)]),
    )
    local = destination_status(
        kind="local",
        provider_name="local",
        display_name="External storage",
        management="cli",
        configured=False,
        provider=None,
    )
    status = summarize([remote, local])
    assert status.scope == "instance"
    assert status.overall == "protected"
    assert remote.state == "connected"
    assert remote.last_successful_backup_at == last
    assert "path" not in remote.public_dict()


def test_authorization_failure_needs_attention() -> None:
    remote = destination_status(
        kind="remote",
        provider_name="dropbox",
        display_name="Dropbox",
        management="web",
        configured=True,
        provider=Provider(error=BackupProviderError("token rejected")),
    )
    assert remote.state == "needs_attention"
    assert remote.needs_attention is True
    assert "token rejected" not in (remote.message or "")
    assert summarize([remote]).overall == "needs_attention"


def test_configured_destination_without_backup_is_due() -> None:
    remote = destination_status(
        kind="remote",
        provider_name="future-provider",
        display_name="Future Provider",
        management="web",
        configured=True,
        provider=Provider(),
    )
    assert remote.state == "connected"
    assert summarize([remote]).overall == "backup_due"


def test_backup_on_primary_filesystem_does_not_count_as_disaster_recovery(tmp_path) -> None:
    primary = tmp_path / "primary"
    primary.mkdir()
    destination = tmp_path / "backups"
    destination.mkdir()
    provider = LocalBackupProvider(destination)
    assert provider.uses_same_filesystem(primary) is True
    assert provider.uses_same_filesystem(tmp_path / "missing") is None

    stored = StoredBackup("one.whbackup", 10, datetime(2026, 12, 9, tzinfo=UTC))
    local = destination_status(
        kind="local", provider_name="local", display_name="Local storage", management="cli",
        configured=True, provider=Provider([stored]), shares_primary_filesystem=True,
    )
    remote = destination_status(
        kind="remote", provider_name="dropbox", display_name="Dropbox", management="web",
        configured=True, provider=Provider([stored]),
    )
    assert local.state == "connected"
    assert summarize([local]).overall == "needs_attention"
    assert summarize([local, remote]).overall == "protected"
    assert BackupDestinationStatusRead.model_validate(local, from_attributes=True).shares_primary_filesystem is True



def test_reports_capacity_from_the_configured_local_backup_path(monkeypatch, tmp_path) -> None:
    from types import SimpleNamespace

    path = tmp_path / "backup-destination"
    path.mkdir()
    provider = LocalBackupProvider(path)

    def disk_usage(root):
        assert os.fstat(root).st_ino == path.stat().st_ino
        return SimpleNamespace(total=1000, used=125, free=850)

    monkeypatch.setattr("app.infrastructure.backups.local.shutil.disk_usage", disk_usage)
    destination = destination_status(
        kind="local", provider_name="local", display_name="External storage", management="cli",
        configured=True, provider=provider, capacity=provider.storage_capacity(),
    )
    public = BackupDestinationStatusRead.model_validate(destination, from_attributes=True)
    assert public.capacity.model_dump() == {"total_bytes": 1000, "used_bytes": 125, "free_bytes": 850}
    assert str(path) not in public.model_dump_json()
    assert LocalBackupProvider(tmp_path / "missing").storage_capacity() is None
