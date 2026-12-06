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


class LabelPrinter(Protocol):
    async def submit(self, operation_id: str, payload: str) -> LabelPrintResult: ...


async def print_identifier_label(
    session: AsyncSession,
    actor: ActorContext,
    public_id: str,
    operation_id: UUID,
    printer: LabelPrinter,
) -> LabelPrintResult:
    identifier, _ = await resolve_identifier(session, actor, public_id)
    if identifier.medium is not IdentifierMedium.QR or identifier.payload_version != 1:
        raise InvalidIdentifierTransition("Only active version 1 QR identifiers can be printed")

    # The printer receives the canonical opaque payload and a scoped operation key.
    operation_key = sha256(f"{identifier.workspace_id}:{actor.user_id}:{operation_id}".encode())
    payload = identifier_payload(identifier.public_id, identifier.payload_version)
    return await printer.submit(operation_key.hexdigest(), payload)
