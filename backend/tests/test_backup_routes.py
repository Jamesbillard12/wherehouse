from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlparse

import pytest

from app.api.dependencies import Principal
from app.api.v1.routes import backups
from app.core.config import Settings
from app.infrastructure.backups.dropbox_credentials import DropboxCredentialStore


class OwnerSession:
    async def scalar(self, _query):
        return "membership-id"


def principal() -> Principal:
    return Principal(user=SimpleNamespace(id="user-id"), method="user_session")


@pytest.mark.asyncio
async def test_connect_callback_and_disconnect_oauth_flow(monkeypatch, tmp_path) -> None:
    settings = Settings(
        dropbox_app_key="app-key",
        dropbox_credential_file=str(tmp_path / "dropbox.json"),
        dropbox_redirect_uri="https://wherehouse.example/api/v1/backups/providers/dropbox/callback",
    )
    monkeypatch.setattr(backups, "get_settings", lambda: settings)
    connected = await backups.connect_dropbox(principal(), OwnerSession())
    query = parse_qs(urlparse(connected["authorization_url"]).query)

    assert query["client_id"] == ["app-key"]
    assert query["code_challenge_method"] == ["S256"]
    assert "code_verifier" not in connected["authorization_url"]
    assert "refresh" not in connected["authorization_url"]

    monkeypatch.setattr(backups, "exchange_dropbox_code", lambda _fields: "refresh-secret")
    response = await backups.dropbox_callback(code="authorization-code", state=query["state"][0])
    assert response.status_code == 303
    assert DropboxCredentialStore(settings.dropbox_credential_file).load() == "refresh-secret"

    await backups.disconnect_dropbox(principal(), OwnerSession())
    assert DropboxCredentialStore(settings.dropbox_credential_file).load() is None


@pytest.mark.asyncio
async def test_oauth_state_is_single_use(monkeypatch, tmp_path) -> None:
    settings = Settings(
        dropbox_app_key="app-key",
        dropbox_credential_file=str(tmp_path / "dropbox.json"),
    )
    monkeypatch.setattr(backups, "get_settings", lambda: settings)
    with pytest.raises(Exception) as error:
        await backups.dropbox_callback(code="code", state="unknown")
    assert error.value.status_code == 400


@pytest.mark.asyncio
async def test_manual_dropbox_connect_requires_initiating_owner_and_one_time_code(monkeypatch, tmp_path):
    settings = Settings(
        dropbox_app_key="app-key",
        dropbox_redirect_uri=None,
        dropbox_credential_file=str(tmp_path / "dropbox.json"),
    )
    monkeypatch.setattr(backups, "get_settings", lambda: settings)
    authorization = await backups.connect_dropbox(principal(), OwnerSession())
    query = parse_qs(urlparse(authorization["authorization_url"]).query)
    assert authorization["mode"] == "code"
    assert "redirect_uri" not in query
    assert query["token_access_type"] == ["offline"]
    assert query["code_challenge_method"] == ["S256"]
    body = backups.DropboxCode(code=" one-time-code ", state=authorization["state"])

    with pytest.raises(Exception) as wrong_owner:
        await backups.complete_dropbox(
            body, Principal(user=SimpleNamespace(id="another-id"), method="user_session"),
            OwnerSession(),
        )
    assert wrong_owner.value.status_code == 400
    with pytest.raises(Exception) as callback:
        await backups.dropbox_callback(code=body.code, state=body.state)
    assert callback.value.status_code == 400

    def exchange(fields):
        assert fields["code"] == "one-time-code"
        assert len(fields["code_verifier"]) > 43
        assert "redirect_uri" not in fields
        return "refresh-secret"

    monkeypatch.setattr(backups, "exchange_dropbox_code", exchange)
    await backups.complete_dropbox(body, principal(), OwnerSession())
    assert DropboxCredentialStore(settings.dropbox_credential_file).load() == "refresh-secret"
    with pytest.raises(Exception) as replay:
        await backups.complete_dropbox(body, principal(), OwnerSession())
    assert replay.value.status_code == 400


@pytest.mark.asyncio
async def test_web_backup_uses_appliance_version_without_package_metadata(monkeypatch, tmp_path):
    settings = Settings(backup_staging_dir=str(tmp_path))
    monkeypatch.setenv("WHEREHOUSE_VERSION", "0.1.11")
    monkeypatch.setattr(backups, "get_settings", lambda: settings)
    monkeypatch.setattr(backups, "ensure_operation_space", Mock())
    monkeypatch.setattr(backups, "provider_from_settings", Mock())
    monkeypatch.setattr(backups, "canonical_media_keys", AsyncMock(return_value=[]))
    monkeypatch.setattr(backups, "workspace_identities", AsyncMock(return_value=[]))
    monkeypatch.setattr(backups, "get_image_storage", Mock())
    monkeypatch.setattr(backups, "schema_revision", lambda: "head")
    artifact = Mock()
    monkeypatch.setattr(backups, "create_artifact", artifact)
    service = Mock()
    service.return_value.store_verified.return_value = SimpleNamespace(key="test.whbackup", size=100)
    monkeypatch.setattr(backups, "BackupService", service)

    result = await backups.run_remote_backup("dropbox", principal(), OwnerSession())

    assert result == {"key": "test.whbackup", "size": 100}
    assert artifact.call_args.args[4] == "0.1.11"
    service.return_value.store_verified.assert_called_once_with(artifact.return_value)


@pytest.mark.asyncio
async def test_backup_history_is_owner_only_and_filters_nonbackup_names(monkeypatch):
    service = Mock()
    key = "wherehouse-scheduled-20261209T133000Z-a1b2c3d4.whbackup"
    service.return_value.list.return_value = [
        SimpleNamespace(key=key, modified_at=None, size=1234),
        SimpleNamespace(key="unrelated file.whbackup", modified_at=None, size=10),
    ]
    monkeypatch.setattr(backups, "BackupService", service)
    monkeypatch.setattr(backups, "provider_from_settings", Mock())
    device = Principal(user=principal().user, method="device")
    with pytest.raises(Exception) as failure:
        await backups.backup_history("local", device, OwnerSession())
    assert failure.value.status_code == 403
    service.assert_not_called()

    history = await backups.backup_history("local", principal(), OwnerSession())
    assert [entry.model_dump() for entry in history] == [{"key": key, "stored_at": None, "size": 1234}]


@pytest.mark.asyncio
async def test_insufficient_staging_space_returns_an_actionable_error(monkeypatch):
    monkeypatch.setattr(
        backups, "ensure_operation_space", Mock(side_effect=RuntimeError("Insufficient free space"))
    )
    artifact = Mock()
    monkeypatch.setattr(backups, "create_artifact", artifact)

    with pytest.raises(Exception) as failure:
        await backups.run_remote_backup("dropbox", principal(), OwnerSession())
    assert failure.value.status_code == 503
    assert failure.value.detail == "Insufficient free space"
    artifact.assert_not_called()


@pytest.mark.asyncio
async def test_restore_requires_a_signed_in_owner(monkeypatch) -> None:
    from fastapi import HTTPException

    monkeypatch.setattr(backups, "get_settings", lambda: Settings(storage_management_enabled=True))
    device = Principal(user=principal().user, method="device")
    with pytest.raises(HTTPException) as device_error:
        await backups.restore_status(device, OwnerSession())
    assert device_error.value.status_code == 403

    member = SimpleNamespace(scalar=AsyncMock(return_value=None))
    with pytest.raises(HTTPException) as member_error:
        await backups.restore_status(principal(), member)
    assert member_error.value.status_code == 403


@pytest.mark.asyncio
async def test_restore_cannot_start_without_typed_confirmation(monkeypatch) -> None:
    from fastapi import HTTPException

    monkeypatch.setattr(backups, "get_settings", lambda: Settings(storage_management_enabled=True))
    payload = backups.RestoreRequest(
        provider="local", key="wherehouse-20261206T040000Z-abcdef12.whbackup",
        confirmation="restore", operation_id="a" * 32,
    )
    with pytest.raises(HTTPException) as rejection:
        await backups.start_restore(payload, principal(), OwnerSession())
    assert rejection.value.status_code == 422
