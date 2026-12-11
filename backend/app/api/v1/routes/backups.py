from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal
from urllib import error, parse, request

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select

from app.api.dependencies import PrincipalDep, SessionDep
from app.application.backups.artifact import create_artifact
from app.application.backups.cli import (
    application_version,
    canonical_media_keys,
    provider_from_settings,
    schema_revision,
    workspace_identities,
)
from app.application.backups.errors import BackupError
from app.application.backups.media import SelectedMediaRepository
from app.application.backups.restore import BACKUP_KEY_PATTERN, CONFIRM_RESTORE, RestoreReceipts
from app.application.backups.service import BackupService
from app.application.backups.status import destination_status, summarize
from app.application.system.status import ensure_operation_space
from app.core.config import get_settings
from app.infrastructure.appliance_updates import ApplianceUpdateClient
from app.infrastructure.backups import DropboxBackupProvider, LocalBackupProvider, PostgresBackup
from app.infrastructure.backups.dropbox_credentials import DropboxCredentialStore
from app.infrastructure.backups.local_config import LocalDestinationStore
from app.infrastructure.backups.lock import appliance_backup_lock
from app.models import WorkspaceMembership, WorkspaceRole
from app.schemas.backups import BackupHistoryEntry, BackupStatusRead
from app.services.image_storage import get_image_storage

router = APIRouter()


@dataclass(frozen=True)
class DropboxAuthorization:
    expires_at: float
    verifier: str
    user_id: str
    redirect_uri: str | None


_oauth_states: dict[str, DropboxAuthorization] = {}


class DropboxCode(BaseModel):
    state: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]


def exchange_dropbox_code(fields: dict[str, str]) -> str | None:
    with request.urlopen(
        request.Request(
            "https://api.dropboxapi.com/oauth2/token",
            data=parse.urlencode(fields).encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        ),
        timeout=30,
    ) as response:
        return json.loads(response.read()).get("refresh_token")


async def require_instance_owner(principal: PrincipalDep, session: SessionDep) -> None:
    owner = await session.scalar(
        select(WorkspaceMembership.id).where(
            WorkspaceMembership.user_id == principal.user.id,
            WorkspaceMembership.role == WorkspaceRole.OWNER,
        )
    )
    if owner is None:
        raise HTTPException(status_code=403, detail="Instance owner access required")


def current_status():
    settings = get_settings()
    local_config = LocalDestinationStore(settings.backup_local_config_file).load()
    local_path = local_config.path if local_config else Path(settings.backup_local_dir)
    local = LocalBackupProvider.from_config(local_config, settings.backup_local_dir)
    credential_store = DropboxCredentialStore(settings.dropbox_credential_file)
    refresh_token = credential_store.load() or settings.dropbox_refresh_token
    dropbox_configured = bool(settings.dropbox_app_key and refresh_token)
    dropbox = (
        DropboxBackupProvider(
            settings.dropbox_app_key or "",
            refresh_token or "",
            settings.dropbox_app_secret,
            settings.dropbox_backup_folder,
        )
        if dropbox_configured
        else None
    )
    return summarize(
        [
            destination_status(
                kind="remote",
                provider_name="dropbox",
                display_name="Dropbox",
                management="web",
                configured=dropbox_configured,
                provider=dropbox,
            ),
            destination_status(
                kind="local",
                provider_name="local",
                display_name=local_config.label if local_config else "External storage",
                management="cli",
                configured=local_config is not None or local_path.expanduser().is_dir(),
                provider=local,
                capacity=local.storage_capacity(),
                shares_primary_filesystem=(
                    local.uses_same_filesystem(Path(settings.appliance_data_dir))
                    if settings.storage_management_enabled else None
                ),
            ),
        ]
    )


@router.get("/backups/status", response_model=BackupStatusRead)
async def backup_status(_principal: PrincipalDep) -> BackupStatusRead:
    status = await asyncio.to_thread(current_status)
    return BackupStatusRead.model_validate(status, from_attributes=True)


@router.post("/backups/providers/{provider_name}/run", status_code=202)
async def run_remote_backup(
    provider_name: str, principal: PrincipalDep, session: SessionDep
) -> dict[str, str | int]:
    if provider_name != "dropbox":
        raise HTTPException(status_code=404, detail="Remote backup provider is not supported")
    await require_instance_owner(principal, session)
    settings = get_settings()
    try:
        ensure_operation_space(Path(settings.backup_staging_dir), 512 * 1024 * 1024)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    try:
        with appliance_backup_lock(
            Path(settings.appliance_data_dir), enabled=settings.storage_management_enabled
        ):
            provider = provider_from_settings(provider_name)
            keys = await canonical_media_keys()
            workspace_metadata = await workspace_identities()
            media = SelectedMediaRepository(get_image_storage(), keys)
            database = PostgresBackup(settings.database_url)
            artifact = await asyncio.to_thread(
                create_artifact,
                Path(settings.backup_staging_dir),
                database,
                media,
                schema_revision(),
                application_version(),
                workspace_metadata,
            )
            if settings.storage_management_enabled:
                receipts = RestoreReceipts(Path(settings.appliance_data_dir) / "config")
                database_bytes = await asyncio.to_thread(database.database_size)
                await asyncio.to_thread(receipts.record, artifact, database_bytes)
            stored = await asyncio.to_thread(BackupService(provider).store_verified, artifact)
            return {"key": stored.key, "size": stored.size}
    except BlockingIOError as error:
        raise HTTPException(status_code=409, detail="A backup is already running") from error
    except BackupError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


class RestoreRequest(BaseModel):
    provider: Literal["local", "dropbox"]
    key: str = Field(pattern=f"^{BACKUP_KEY_PATTERN}$")
    confirmation: str = Field(max_length=32)
    operation_id: str = Field(pattern=r"^[a-f0-9]{32}$")


@router.get("/backups/history")
async def backup_history(
    provider: Literal["local", "dropbox"], principal: PrincipalDep, session: SessionDep,
) -> list[BackupHistoryEntry]:
    if principal.method != "user_session":
        raise HTTPException(status_code=403, detail="Sign in as an instance owner to read backup history")
    await require_instance_owner(principal, session)
    try:
        stored = await asyncio.to_thread(lambda: BackupService(provider_from_settings(provider)).list())
    except (BackupError, OSError) as exc:
        raise HTTPException(status_code=503, detail="Could not read backup history from this destination") from exc
    return [
        BackupHistoryEntry(key=entry.key, stored_at=entry.modified_at, size=entry.size)
        for entry in stored if re.fullmatch(BACKUP_KEY_PATTERN, entry.key)
    ][:30]


async def restore_access(principal: PrincipalDep, session: SessionDep) -> ApplianceUpdateClient:
    if principal.method != "user_session":
        raise HTTPException(status_code=403, detail="Sign in as an instance owner to restore")
    await require_instance_owner(principal, session)
    settings = get_settings()
    if not settings.storage_management_enabled:
        raise HTTPException(status_code=404, detail="In-app restore requires a WhereHouse appliance")
    return ApplianceUpdateClient(settings.appliance_update_socket)


async def restore_request(client: ApplianceUpdateClient, operation: str, payload: dict | None = None) -> dict:
    try:
        return await asyncio.to_thread(client.request, operation, payload)
    except RuntimeError as error:
        if "already running" in str(error):
            raise HTTPException(status_code=409, detail="An appliance operation is already running") from error
        raise HTTPException(status_code=503, detail="Appliance restore is unavailable") from error
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Appliance restore is unavailable") from error


@router.get("/backups/restore/status")
async def restore_status(principal: PrincipalDep, session: SessionDep) -> dict:
    client = await restore_access(principal, session)
    return await restore_request(client, "restore.status")


@router.get("/backups/restore/options")
async def restore_options(principal: PrincipalDep, session: SessionDep, provider: Literal["local", "dropbox"]) -> list[dict]:
    client = await restore_access(principal, session)
    await restore_request(client, "restore.status")
    try:
        receipts = RestoreReceipts(Path(get_settings().appliance_data_dir) / "config")
        return await asyncio.to_thread(
            receipts.list, provider_from_settings(provider), schema_revision()
        )
    except (BackupError, OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Could not read backups from this destination") from error


@router.post("/backups/restore", status_code=202)
async def start_restore(payload: RestoreRequest, principal: PrincipalDep, session: SessionDep) -> dict:
    client = await restore_access(principal, session)
    if payload.confirmation != CONFIRM_RESTORE:
        raise HTTPException(status_code=422, detail=f"Type {CONFIRM_RESTORE} to continue")
    # The host worker checks the receipt again before executing the restored database.
    receipt = RestoreReceipts(Path(get_settings().appliance_data_dir) / "config").read(payload.key)
    if not receipt or receipt["schema_revision"] != schema_revision():
        raise HTTPException(status_code=422, detail="Choose a compatible backup made on this appliance")
    return await restore_request(client, "restore.start", payload.model_dump())


@router.post("/backups/providers/dropbox/connect")
async def connect_dropbox(principal: PrincipalDep, session: SessionDep) -> dict[str, str]:
    await require_instance_owner(principal, session)
    settings = get_settings()
    if not settings.dropbox_app_key:
        raise HTTPException(status_code=503, detail="Dropbox app key is not configured")
    now = time.monotonic()
    for expired_state, pending in list(_oauth_states.items()):
        if pending.expires_at < now:
            del _oauth_states[expired_state]
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    redirect = settings.dropbox_redirect_uri or None
    _oauth_states[state] = DropboxAuthorization(now + 600, verifier, str(principal.user.id), redirect)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    query = {
        "client_id": settings.dropbox_app_key,
        "response_type": "code",
        "token_access_type": "offline",
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "state": state,
    }
    if redirect:
        query["redirect_uri"] = redirect
    return {
        "authorization_url": f"https://www.dropbox.com/oauth2/authorize?{parse.urlencode(query)}",
        "mode": "redirect" if redirect else "code",
        "state": state,
    }


def claim_authorization(state: str, user_id: str | None = None) -> DropboxAuthorization:
    pending = _oauth_states.get(state)
    if (
        pending is None
        or pending.expires_at < time.monotonic()
        or (user_id is None and not pending.redirect_uri)
        or (user_id is not None and (pending.redirect_uri or pending.user_id != user_id))
    ):
        raise HTTPException(status_code=400, detail="Dropbox authorization is unavailable; start again")
    return _oauth_states.pop(state)


async def store_dropbox_authorization(code: str, pending: DropboxAuthorization) -> None:
    settings = get_settings()
    fields = {
        "code": code,
        "grant_type": "authorization_code",
        "client_id": settings.dropbox_app_key or "",
        "code_verifier": pending.verifier,
    }
    if pending.redirect_uri:
        fields["redirect_uri"] = pending.redirect_uri
    if settings.dropbox_app_secret:
        fields["client_secret"] = settings.dropbox_app_secret
    try:
        with appliance_backup_lock(
            Path(settings.appliance_data_dir), enabled=settings.storage_management_enabled
        ):
            refresh_token = await asyncio.to_thread(exchange_dropbox_code, fields)
            if not refresh_token:
                raise HTTPException(status_code=502, detail="Dropbox did not provide offline authorization")
            DropboxCredentialStore(settings.dropbox_credential_file).save(refresh_token)
    except BlockingIOError as error:
        raise HTTPException(status_code=409, detail="Try reconnecting Dropbox after the backup finishes") from error
    except (error.HTTPError, error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=502, detail="Dropbox authorization could not be completed"
        ) from exc


@router.post("/backups/providers/dropbox/complete", status_code=204)
async def complete_dropbox(body: DropboxCode, principal: PrincipalDep, session: SessionDep) -> None:
    await require_instance_owner(principal, session)
    await store_dropbox_authorization(body.code, claim_authorization(body.state, str(principal.user.id)))


@router.get("/backups/providers/dropbox/callback", include_in_schema=False)
async def dropbox_callback(code: str = Query(), state: str = Query()) -> RedirectResponse:
    await store_dropbox_authorization(code, claim_authorization(state))
    return RedirectResponse(url="/settings/backups?dropbox=connected", status_code=303)


@router.delete("/backups/providers/dropbox", status_code=204)
async def disconnect_dropbox(principal: PrincipalDep, session: SessionDep) -> None:
    await require_instance_owner(principal, session)
    settings = get_settings()
    if settings.dropbox_refresh_token:
        raise HTTPException(
            status_code=409,
            detail="Dropbox is configured by environment; remove it from server configuration",
        )
    try:
        with appliance_backup_lock(
            Path(settings.appliance_data_dir), enabled=settings.storage_management_enabled
        ):
            DropboxCredentialStore(settings.dropbox_credential_file).delete()
    except BlockingIOError as error:
        raise HTTPException(status_code=409, detail="Wait for the backup to finish before removing Dropbox") from error
