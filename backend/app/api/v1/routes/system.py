import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.dependencies import PrincipalDep, SessionDep, require_workspace_access
from app.api.v1.routes.backups import require_instance_owner
from app.application.system.status import read_system_status
from app.core.config import get_settings
from app.infrastructure.appliance_updates import ApplianceUpdateClient
from app.infrastructure.printer_discovery import read_printer_discovery
from app.models import WorkspaceMembership, WorkspaceRole
from app.schemas.printers import PrinterDiscoveryRead

router = APIRouter()


async def require_printer_owner(principal: PrincipalDep, session: SessionDep) -> None:
    if principal.device_workspace_id is not None:
        await require_workspace_access(principal.device_workspace_id, principal, session, owner=True)
    else:
        await require_instance_owner(principal, session)


@router.get("/system/printers/discovery")
async def discover_printers(principal: PrincipalDep, session: SessionDep) -> PrinterDiscoveryRead:
    await require_printer_owner(principal, session)
    try:
        payload = await read_printer_discovery(get_settings().printer_discovery_socket)
        if payload.get("status") == "timeout":
            raise TimeoutError
        if payload.get("status") != "ok":
            raise ValueError("Printer discovery failed")
        return PrinterDiscoveryRead.model_validate(payload)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Printer discovery timed out") from exc
    except (OSError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Printer discovery is unavailable") from exc


@router.get("/system/status")
async def system_status(session: SessionDep) -> dict:
    try:
        status = await read_system_status(session, get_settings())
    except Exception as exc:
        raise HTTPException(status_code=503, detail="WhereHouse is not ready") from exc
    return status.public_dict()


def update_client() -> ApplianceUpdateClient:
    return ApplianceUpdateClient(get_settings().appliance_update_socket)


async def update_request(operation: str) -> dict:
    try:
        return await asyncio.to_thread(update_client().request, operation)
    except RuntimeError as exc:
        if "already running" in str(exc):
            raise HTTPException(status_code=409, detail="An appliance operation is already running") from exc
        raise HTTPException(status_code=503, detail="Appliance update service is unavailable") from exc
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Appliance update service is unavailable") from exc


def unavailable_update_status() -> dict:
    settings = get_settings()
    current = settings.wherehouse_version or settings.appliance_image_version or "development"
    return {
        "currentVersion": current,
        "latestVersion": None,
        "targetVersion": None,
        "updateAvailable": False,
        "channel": "stable",
        "phase": "failed",
        "progress": 0,
        "message": "Installed version is available, but the appliance updater is unavailable",
        "lastCheckedAt": None,
        "errorCode": "updater_unavailable",
        "errorMessage": "Appliance update service is unavailable",
        "rollbackPerformed": False,
        "serviceAvailable": False,
    }


async def appliance_request(operation: str, payload: dict | None = None) -> dict:
    try:
        return await asyncio.to_thread(update_client().request, operation, payload)
    except RuntimeError as exc:
        if "already running" in str(exc):
            raise HTTPException(status_code=409, detail="An appliance operation is already running") from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Appliance operation service is unavailable") from exc


async def require_appliance_owner(principal: PrincipalDep, session: SessionDep) -> None:
    owners = int(await session.scalar(select(func.count(WorkspaceMembership.id)).where(
        WorkspaceMembership.role == WorkspaceRole.OWNER)) or 0)
    if owners == 0 and principal.method == "user_session":
        return
    await require_instance_owner(principal, session)


class PrinterSelectionRequest(BaseModel):
    printer_id: str = Field(min_length=1, max_length=133)


class BackupScheduleRequest(BaseModel):
    frequency: Literal["off", "daily", "weekly"]
    time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    timeZone: str = Field(min_length=1, max_length=128)
    weekday: int = Field(ge=0, le=6)
    destinations: list[Literal["local", "dropbox"]] = Field(max_length=2)
    retentionCount: int | None = Field(default=None, strict=True, ge=1, le=30)


class PrepareStorageRequest(BaseModel):
    device_id: str = Field(min_length=1, max_length=128)
    expected_device_id: str = Field(min_length=1, max_length=128)
    confirmation: str = Field(max_length=64)


class SetupStorageRequest(BaseModel):
    device_id: str = Field(min_length=1, max_length=128)
    filesystem_uuid: str | None = Field(default=None, min_length=4, max_length=64)
    confirmation: str = Field(default="", max_length=64)


class MigrateStorageRequest(BaseModel):
    filesystem_uuid: str = Field(min_length=4, max_length=64)


class EnableNasRequest(BaseModel):
    username: str = Field(min_length=1, max_length=31)
    password: str = Field(min_length=12, max_length=128)


class NasQuotaRequest(BaseModel):
    limitGiB: int = Field(strict=True, ge=1, le=1024**2)


class EnableRemoteAdminRequest(BaseModel):
    public_key: str = Field(min_length=32, max_length=8192)


class UpdatePolicyRequest(BaseModel):
    policy: str = Field(pattern="^(off|security|all)$")


class PostgresUpdateRequest(BaseModel):
    version: str = Field(pattern=r"^17\.(0|[1-9][0-9]{0,3})$")


async def require_postgres_update_owner(principal: PrincipalDep, session: SessionDep) -> None:
    if principal.method != "user_session":
        raise HTTPException(status_code=403, detail="An instance owner must sign in to manage PostgreSQL updates")
    await require_instance_owner(principal, session)


@router.get("/system/postgresql-update")
async def postgres_update_status(principal: PrincipalDep, session: SessionDep) -> dict:
    await require_postgres_update_owner(principal, session)
    try:
        return await appliance_request("postgresql.status")
    except HTTPException as exc:
        if exc.status_code == 422 and exc.detail == "Unsupported operation":
            return {"phase": "unsupported", "message": "Restart the Pi to load the latest appliance controller."}
        raise


@router.post("/system/postgresql-update/check", status_code=202)
async def check_postgres_update(principal: PrincipalDep, session: SessionDep) -> dict:
    await require_postgres_update_owner(principal, session)
    return await appliance_request("postgresql.check")


@router.post("/system/postgresql-update/install", status_code=202)
async def install_postgres_update(body: PostgresUpdateRequest, principal: PrincipalDep, session: SessionDep) -> dict:
    await require_postgres_update_owner(principal, session)
    return await appliance_request("postgresql.install", {"version": body.version})


@router.get("/system/update")
async def update_status(principal: PrincipalDep) -> dict:
    try:
        status = await update_request("status")
        status["serviceAvailable"] = True
        return status
    except HTTPException as exc:
        if exc.status_code != 503:
            raise
        return unavailable_update_status()


@router.post("/system/update/check")
async def check_update(principal: PrincipalDep, session: SessionDep) -> dict:
    await require_instance_owner(principal, session)
    return await update_request("check")


@router.post("/system/update/install", status_code=202)
async def install_update(principal: PrincipalDep, session: SessionDep) -> dict:
    await require_instance_owner(principal, session)
    return await update_request("install")


@router.get("/system/update/policy")
async def update_policy(principal: PrincipalDep) -> dict:
    return await appliance_request("update_policy.status")


@router.put("/system/update/policy")
async def set_update_policy(body: UpdatePolicyRequest, principal: PrincipalDep, session: SessionDep) -> dict:
    await require_instance_owner(principal, session)
    return await appliance_request("update_policy.set", {"policy": body.policy})


@router.get("/system/printers/options")
async def printer_options(principal: PrincipalDep, session: SessionDep) -> dict:
    await require_printer_owner(principal, session)
    return await appliance_request("printer.options")


@router.put("/system/printers/selection")
async def select_printer(body: PrinterSelectionRequest, principal: PrincipalDep, session: SessionDep) -> dict:
    await require_printer_owner(principal, session)
    return await appliance_request("printer.select", {"printerId": body.printer_id})


@router.get("/system/backup-schedule")
async def backup_schedule(principal: PrincipalDep, session: SessionDep) -> dict | None:
    await require_instance_owner(principal, session)
    if not get_settings().storage_management_enabled:
        return None
    try:
        return await appliance_request("backup.schedule")
    except HTTPException as exc:
        if exc.detail == "Unsupported operation":
            raise HTTPException(status_code=503, detail="Update the appliance controller to schedule backups") from exc
        raise


@router.put("/system/backup-schedule")
async def set_backup_schedule(
    body: BackupScheduleRequest, principal: PrincipalDep, session: SessionDep
) -> dict:
    await require_instance_owner(principal, session)
    if not get_settings().storage_management_enabled:
        raise HTTPException(status_code=404, detail="Appliance backup scheduling is unavailable")
    return await appliance_request("backup.schedule.set", body.model_dump(exclude_none=True))


@router.get("/system/storage")
async def storage_status(principal: PrincipalDep) -> dict:
    return await appliance_request("storage.status")


@router.post("/system/storage/setup", status_code=202)
async def setup_storage(body: SetupStorageRequest, principal: PrincipalDep, session: SessionDep) -> dict:
    await require_appliance_owner(principal, session)
    await appliance_request("storage.setup", {
        "deviceId": body.device_id, "filesystemUuid": body.filesystem_uuid,
        "confirmation": body.confirmation,
    })
    return {"accepted": True}


@router.post("/system/storage/prepare")
async def prepare_storage(body: PrepareStorageRequest, principal: PrincipalDep, session: SessionDep) -> dict:
    await require_appliance_owner(principal, session)
    return await appliance_request("storage.prepare", {"deviceId": body.device_id,
        "expectedDeviceId": body.expected_device_id, "confirmation": body.confirmation})


@router.post("/system/storage/migrate")
async def migrate_storage(body: MigrateStorageRequest, principal: PrincipalDep, session: SessionDep) -> dict:
    await require_appliance_owner(principal, session)
    return await appliance_request("storage.migrate", {"filesystemUuid": body.filesystem_uuid})


@router.post("/system/nas/enable")
async def enable_nas(body: EnableNasRequest, principal: PrincipalDep, session: SessionDep) -> dict:
    await require_appliance_owner(principal, session)
    return await appliance_request("nas.enable", body.model_dump())


@router.post("/system/nas/disable")
async def disable_nas(principal: PrincipalDep, session: SessionDep) -> dict:
    await require_appliance_owner(principal, session)
    return await appliance_request("nas.disable")


@router.put("/system/nas/quota")
async def set_nas_quota(body: NasQuotaRequest, principal: PrincipalDep, session: SessionDep) -> dict:
    if principal.method != "user_session":
        raise HTTPException(status_code=403, detail="An instance owner must sign in to change the NAS quota")
    await require_instance_owner(principal, session)
    return await appliance_request("nas.quota.set", body.model_dump())


@router.get("/system/remote-administration")
async def remote_administration_status(principal: PrincipalDep, session: SessionDep) -> dict:
    await require_appliance_owner(principal, session)
    return await appliance_request("remote_admin.status")


@router.post("/system/remote-administration/enable")
async def enable_remote_administration(
    body: EnableRemoteAdminRequest, principal: PrincipalDep, session: SessionDep
) -> dict:
    await require_appliance_owner(principal, session)
    return await appliance_request("remote_admin.enable", {"publicKey": body.public_key})


@router.post("/system/remote-administration/disable")
async def disable_remote_administration(principal: PrincipalDep, session: SessionDep) -> dict:
    await require_appliance_owner(principal, session)
    return await appliance_request("remote_admin.disable")
