from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select

from app.api.dependencies import PrincipalDep, SessionDep, require_workspace_access
from app.application.context import ActorContext
from app.application.identifiers.capabilities import (
    IdentifierAccessDenied,
    IdentifierConflict,
    IdentifierNotFound,
    InvalidIdentifierTransition,
    RegisterIdentifier,
    activate_identifier,
    activate_pending_nfc_identifier,
    create_identifier,
    identifier_payload,
    resolve_identifier,
    revoke_identifier,
)
from app.application.printing.labels import (
    LabelFormat,
    LabelPrintResult,
    preview_identifier_label,
    print_identifier_label,
)
from app.core.config import get_settings
from app.infrastructure.label_printer import ApplianceLabelPrinter
from app.models import Container, Item, PhysicalIdentifier
from app.models.core import IdentifierStatus
from app.schemas.core import IdentifierCreate, IdentifierRead, IdentifierResolution
from app.services.realtime import realtime_hub

router = APIRouter()


class LabelPrintRequest(BaseModel):
    operation_id: UUID
    format: LabelFormat = "standard"


def actor_for(principal, workspace_id: UUID | None = None) -> ActorContext:
    return ActorContext(
        user_id=principal.user.id, client=principal.method, device_id=principal.device_id,
        workspace_id=workspace_id,
    )


def map_identifier_error(error: Exception) -> HTTPException:
    if isinstance(error, IdentifierAccessDenied):
        return HTTPException(status_code=403, detail=str(error))
    if isinstance(error, IdentifierNotFound):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, (InvalidIdentifierTransition, IdentifierConflict)):
        return HTTPException(status_code=409, detail=str(error))
    raise error


def identifier_read(identifier: PhysicalIdentifier) -> dict:
    return {
        "id": identifier.id, "workspace_id": identifier.workspace_id,
        "public_id": identifier.public_id, "target_type": identifier.target_type,
        "target_id": identifier.target_id, "medium": identifier.medium,
        "status": identifier.status, "payload_version": identifier.payload_version,
        "payload": identifier_payload(identifier.public_id, identifier.payload_version),
        "created_at": identifier.created_at, "updated_at": identifier.updated_at,
    }


@router.post("/identifiers", response_model=IdentifierRead, status_code=status.HTTP_201_CREATED)
async def assign_identifier(payload: IdentifierCreate, principal: PrincipalDep, session: SessionDep):
    try:
        identifier, _ = await create_identifier(
            session, actor_for(principal),
            RegisterIdentifier(payload.target_type, payload.target_id, payload.medium),
        )
    except (IdentifierAccessDenied, IdentifierNotFound, IdentifierConflict) as error:
        raise map_identifier_error(error) from error
    return identifier_read(identifier)


@router.get("/identifiers/{public_id}/resolve", response_model=IdentifierResolution)
async def resolve(public_id: str, principal: PrincipalDep, session: SessionDep):
    try:
        identifier, target = await resolve_identifier(session, actor_for(principal), public_id)
    except (IdentifierAccessDenied, IdentifierNotFound) as error:
        raise map_identifier_error(error) from error
    await realtime_hub.publish(
        identifier.workspace_id,
        entity=identifier.target_type.value,
        action="resolved",
        entity_id=identifier.target_id,
        source=principal.method,
        event_type="identifier.resolved",
        details={"area_id": str(target.area_id)} if isinstance(target, Container) else None,
    )
    return {"identifier": identifier_read(identifier), "item": target if isinstance(target, Item) else None, "container": target if isinstance(target, Container) else None}


@router.get("/workspaces/{workspace_id}/identifiers/{public_id}/print-preview")
async def print_preview(
    workspace_id: UUID,
    public_id: str,
    response: Response,
    principal: PrincipalDep,
    session: SessionDep,
    format: LabelFormat = "standard",
) -> dict[str, str | None]:
    await require_workspace_access(workspace_id, principal, session)
    printer = ApplianceLabelPrinter(get_settings().label_print_socket)
    try:
        png = await preview_identifier_label(
            session, actor_for(principal, workspace_id), public_id, printer, format
        )
    except (IdentifierAccessDenied, IdentifierNotFound, InvalidIdentifierTransition) as error:
        raise map_identifier_error(error) from error
    response.headers["Cache-Control"] = "no-store"
    return {"png": png}


@router.post("/workspaces/{workspace_id}/identifiers/{public_id}/print")
async def print_label(
    workspace_id: UUID,
    public_id: str,
    payload: LabelPrintRequest,
    principal: PrincipalDep,
    session: SessionDep,
) -> LabelPrintResult:
    await require_workspace_access(workspace_id, principal, session)
    actor = actor_for(principal, workspace_id)
    printer = ApplianceLabelPrinter(get_settings().label_print_socket)
    try:
        return await print_identifier_label(
            session, actor, public_id, payload.operation_id, printer, payload.format
        )
    except (IdentifierAccessDenied, IdentifierNotFound, InvalidIdentifierTransition) as error:
        raise map_identifier_error(error) from error


@router.get("/workspaces/{workspace_id}/identifiers", response_model=list[IdentifierRead])
async def list_workspace_identifiers(
    workspace_id: UUID, principal: PrincipalDep, session: SessionDep
) -> list[dict]:
    await require_workspace_access(workspace_id, principal, session)
    identifiers = await session.scalars(
        select(PhysicalIdentifier).where(
            PhysicalIdentifier.workspace_id == workspace_id,
            PhysicalIdentifier.status == IdentifierStatus.ACTIVE,
        ).order_by(PhysicalIdentifier.created_at)
    )
    return [identifier_read(value) for value in identifiers]


@router.get("/{target_type}/{target_id}/identifiers", response_model=list[IdentifierRead])
async def list_identifiers(target_type: str, target_id: UUID, principal: PrincipalDep, session: SessionDep):
    if target_type not in {"items", "containers"}:
        raise HTTPException(status_code=404, detail="Identifier target not found")
    kind = "item" if target_type == "items" else "container"
    identifiers = list(await session.scalars(select(PhysicalIdentifier).where(
        PhysicalIdentifier.target_type == kind, PhysicalIdentifier.target_id == target_id,
        PhysicalIdentifier.status == IdentifierStatus.ACTIVE,
    ).order_by(PhysicalIdentifier.created_at)))
    if not identifiers:
        model = Item if kind == "item" else Container
        target = await session.get(model, target_id)
        if target is None:
            raise HTTPException(status_code=404, detail=f"{kind.title()} not found")
        if isinstance(target, Item):
            workspace_id = target.workspace_id
        else:
            from app.models import Area
            area = await session.get(Area, target.area_id)
            workspace_id = area.workspace_id
    else:
        workspace_id = identifiers[0].workspace_id
    await require_workspace_access(workspace_id, principal, session)
    return [identifier_read(value) for value in identifiers]


@router.delete("/identifiers/{identifier_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke(identifier_id: UUID, principal: PrincipalDep, session: SessionDep) -> None:
    try:
        await revoke_identifier(session, actor_for(principal), identifier_id)
    except (IdentifierAccessDenied, IdentifierNotFound) as error:
        raise map_identifier_error(error) from error


@router.post("/identifiers/{identifier_id}/activate", response_model=IdentifierRead)
async def activate(identifier_id: UUID, principal: PrincipalDep, session: SessionDep):
    try:
        identifier = await activate_identifier(session, actor_for(principal), identifier_id)
    except (IdentifierAccessDenied, IdentifierNotFound, InvalidIdentifierTransition) as error:
        raise map_identifier_error(error) from error
    return identifier_read(identifier)


@router.post("/identifiers/{public_id}/activate-pending-nfc", response_model=IdentifierRead)
async def activate_pending_nfc(public_id: str, principal: PrincipalDep, session: SessionDep):
    try:
        identifier = await activate_pending_nfc_identifier(session, actor_for(principal), public_id)
    except (IdentifierAccessDenied, IdentifierNotFound, InvalidIdentifierTransition) as error:
        raise map_identifier_error(error) from error
    return identifier_read(identifier)
