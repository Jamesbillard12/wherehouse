from dataclasses import dataclass
from hashlib import sha256
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.application.context import ActorContext
from app.application.identifiers.capabilities import (
    InvalidIdentifierTransition,
    identifier_payload,
    resolve_identifier,
)
from app.models import IdentifierMedium

PrintStatus = Literal["queued", "offline", "not_configured", "unavailable", "uncertain", "conflict"]


@dataclass(frozen=True)
class LabelPrintResult:
    status: PrintStatus
    job_id: str | None = None
    devices: tuple[str, ...] = ()
    discovery_available: bool = False


@dataclass(frozen=True)
class LabelContent:
    payload: str
    name: str
    code: str


class LabelPrinter(Protocol):
    async def submit(self, operation_id: str, label: LabelContent) -> LabelPrintResult: ...

    async def preview(self, label: LabelContent) -> str | None: ...


async def identifier_label(
    session: AsyncSession, actor: ActorContext, public_id: str
) -> tuple[UUID, LabelContent]:
    identifier, target = await resolve_identifier(session, actor, public_id)
    if identifier.medium is not IdentifierMedium.QR or identifier.payload_version != 1:
        raise InvalidIdentifierTransition("Only active version 1 QR identifiers can be printed")
    return identifier.workspace_id, LabelContent(
        identifier_payload(identifier.public_id, identifier.payload_version), target.name, target.code
    )


async def preview_identifier_label(
    session: AsyncSession, actor: ActorContext, public_id: str, printer: LabelPrinter
) -> str | None:
    _, label = await identifier_label(session, actor, public_id)
    return await printer.preview(label)


async def print_identifier_label(
    session: AsyncSession,
    actor: ActorContext,
    public_id: str,
    operation_id: UUID,
    printer: LabelPrinter,
) -> LabelPrintResult:
    workspace_id, label = await identifier_label(session, actor, public_id)
    operation_key = sha256(f"{workspace_id}:{actor.user_id}:{operation_id}".encode())
    return await printer.submit(operation_key.hexdigest(), label)
