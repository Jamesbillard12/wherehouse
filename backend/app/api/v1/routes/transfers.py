from collections.abc import Awaitable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy.exc import DBAPIError

from app.api.dependencies import PrincipalDep, SessionDep
from app.application.context import ActorContext
from app.application.transfers.capabilities import (
    TransferAccessDenied,
    TransferNotFound,
    TransferService,
    TransferStatus,
)
from app.application.transfers.inventory import TransferConflict
from app.schemas.transfers import TransferCreate, TransferRead, TransferRevision, TransferUpdate
from app.services.realtime import realtime_hub

router = APIRouter(prefix="/workspaces/{workspace_id}/transfers", tags=["transfers"])


def service(workspace_id: UUID, principal: PrincipalDep, session: SessionDep) -> TransferService:
    actor = ActorContext(
        user_id=principal.user.id,
        client=principal.method,
        device_id=principal.device_id,
        workspace_id=principal.device_workspace_id or workspace_id,
    )
    return TransferService(session, actor, workspace_id, realtime_hub)


async def invoke[T](operation: Awaitable[T]) -> T:
    try:
        return await operation
    except TransferAccessDenied as error:
        raise HTTPException(403, str(error)) from error
    except TransferNotFound as error:
        raise HTTPException(404, str(error)) from error
    except TransferConflict as error:
        raise HTTPException(409, str(error)) from error
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) in {"40001", "40P01"}:
            raise HTTPException(
                409, "Inventory changed concurrently. Refresh and try again."
            ) from error
        raise


@router.get("", response_model=list[TransferRead])
async def list_transfers(
    workspace_id: UUID,
    principal: PrincipalDep,
    session: SessionDep,
    status: TransferStatus | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    return await invoke(service(workspace_id, principal, session).list(status, offset, limit))


@router.post("", response_model=TransferRead, status_code=201)
async def create_transfer(
    workspace_id: UUID, payload: TransferCreate, principal: PrincipalDep, session: SessionDep
):
    return await invoke(
        service(workspace_id, principal, session).create(payload.operation_id, payload.command())
    )


@router.get("/{transfer_id}", response_model=TransferRead)
async def get_transfer(
    workspace_id: UUID, transfer_id: UUID, principal: PrincipalDep, session: SessionDep
):
    return await invoke(service(workspace_id, principal, session).get(transfer_id))


@router.put("/{transfer_id}", response_model=TransferRead)
async def update_transfer(
    workspace_id: UUID,
    transfer_id: UUID,
    payload: TransferUpdate,
    principal: PrincipalDep,
    session: SessionDep,
):
    return await invoke(
        service(workspace_id, principal, session).edit(
            transfer_id, payload.revision, payload.command()
        )
    )


@router.post("/{transfer_id}/complete", response_model=TransferRead)
async def complete_transfer(
    workspace_id: UUID,
    transfer_id: UUID,
    payload: TransferRevision,
    principal: PrincipalDep,
    session: SessionDep,
):
    return await invoke(
        service(workspace_id, principal, session).close(transfer_id, payload.revision, "completed")
    )


@router.post("/{transfer_id}/cancel", response_model=TransferRead)
async def cancel_transfer(
    workspace_id: UUID,
    transfer_id: UUID,
    payload: TransferRevision,
    principal: PrincipalDep,
    session: SessionDep,
):
    return await invoke(
        service(workspace_id, principal, session).close(transfer_id, payload.revision, "cancelled")
    )
