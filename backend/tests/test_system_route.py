import asyncio
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import Principal
from app.api.v1.routes import system
from app.main import app


def test_system_status_is_public_and_does_not_expose_paths_or_secrets() -> None:
    status = MagicMock()
    status.public_dict.return_value = {
        "ready": True,
        "initialized": False,
        "instance_id": "instance-id",
        "hostname": "wherehouse.local",
        "application_version": "1.0.0",
        "schema_version": "0013",
        "image_version": "1.0.0",
        "build_date": "2026-09-03",
        "device_model": "Raspberry Pi 5",
        "os_version": "Linux",
        "storage": {
            "state": "healthy",
            "mounted": True,
            "writable": True,
            "free_bytes": 1000,
            "total_bytes": 2000,
            "message": "Storage is healthy.",
        },
        "account_count": 0,
        "workspace_count": 0,
    }
    with patch("app.api.v1.routes.system.read_system_status", return_value=status):
        response = TestClient(app).get("/api/v1/system/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["hostname"] == "wherehouse.local"
    serialized = str(payload).lower()
    assert "password" not in serialized
    assert "/var/lib" not in serialized


def test_update_status_keeps_installed_version_when_updater_is_unavailable() -> None:
    from app.api.v1.routes import system

    with patch.object(system, "update_request", side_effect=system.HTTPException(
        status_code=503, detail="Appliance update service is unavailable"
    )), patch.object(system, "get_settings") as settings:
        settings.return_value.wherehouse_version = "0.1.1"
        settings.return_value.appliance_image_version = "0.1.1"
        payload = asyncio.run(system.update_status(None))
    assert payload["currentVersion"] == "0.1.1"
    assert payload["serviceAvailable"] is False


def test_unavailable_update_status_uses_stable_application_metadata() -> None:
    from app.api.v1.routes import system

    with patch.object(system, "get_settings") as settings:
        settings.return_value.wherehouse_version = "0.1.1"
        settings.return_value.appliance_image_version = "0.1.0"
        payload = system.unavailable_update_status()
    assert payload["currentVersion"] == "0.1.1"
    assert payload["serviceAvailable"] is False


def test_remote_administration_is_owner_guarded_and_key_is_only_forwarded_to_host_boundary() -> None:
    from app.api.v1.routes import system

    body = system.EnableRemoteAdminRequest(public_key="ssh-ed25519 " + "A" * 40)
    with patch.object(system, "require_appliance_owner") as require_owner, patch.object(
        system, "appliance_request", return_value={"enabled": True, "authentication": "public_key",
                                                    "keyFingerprint": "SHA256:test"}
    ) as request:
        payload = asyncio.run(system.enable_remote_administration(body, MagicMock(), MagicMock()))
    require_owner.assert_awaited_once()
    request.assert_awaited_once_with("remote_admin.enable", {"publicKey": body.public_key})
    assert "publicKey" not in payload


def test_postgres_install_is_owner_guarded_and_forwards_only_confirmed_version() -> None:
    principal = Principal(user=MagicMock(), method="user_session")
    with patch.object(system, "require_instance_owner") as owner, patch.object(
        system, "appliance_request", return_value={"phase": "checking"},
    ) as host:
        result = asyncio.run(system.install_postgres_update(
            system.PostgresUpdateRequest(version="17.12"), principal, MagicMock(),
        ))
    assert result == {"phase": "checking"}
    owner.assert_awaited_once()
    host.assert_awaited_once_with("postgresql.install", {"version": "17.12"})


def test_postgres_maintenance_rejects_device_credentials_before_contacting_host() -> None:
    principal = Principal(user=MagicMock(), method="device")
    with patch.object(system, "appliance_request") as host, pytest.raises(system.HTTPException) as reason:
        asyncio.run(system.check_postgres_update(principal, MagicMock()))
    assert reason.value.status_code == 403
    host.assert_not_awaited()


def test_nas_quota_requires_owner_and_only_passes_gib_to_host() -> None:
    body = system.NasQuotaRequest(limitGiB=30)
    with patch.object(system, "require_instance_owner") as owner, patch.object(
        system, "appliance_request", return_value={"limitBytes": 30 * 1024**3},
    ) as host:
        principal = Principal(user=MagicMock(), method="user_session")
        asyncio.run(system.set_nas_quota(body, principal, MagicMock()))
        owner.assert_awaited_once()
        host.assert_awaited_once_with("nas.quota.set", {"limitGiB": 30})
        host.reset_mock()
        with pytest.raises(system.HTTPException) as reason:
            asyncio.run(system.set_nas_quota(body, Principal(user=MagicMock(), method="device"), MagicMock()))
        assert reason.value.status_code == 403
        host.assert_not_awaited()
