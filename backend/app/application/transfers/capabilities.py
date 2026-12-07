from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.context import ActorContext
from app.application.locations.capabilities import lock_workspace_location_writes
from app.application.transfers.inventory import Entry, Location, TransferConflict, TransferInventory
from app.models import InventoryTransfer, User, WorkspaceMembership, WorkspaceRole

TransferStatus = Literal["pending", "completed", "cancelled"]
TransferAction = Literal["created", "updated", "completed", "cancelled"]


class TransferAccessDenied(Exception):
    pass


class TransferNotFound(Exception):
    pass


class TransferEvents(Protocol):
    async def publish(
        self,
        workspace_id: UUID,
        *,
        entity: str,
        action: str,
        entity_id: UUID,
        source: str,
        event_type: str,
        details: dict[str, str],
    ) -> None: ...


@dataclass(frozen=True)
class DraftTransfer:
    source: Location
    destination: Location
    entries: list[Entry]
    notes: str = ""

    def digest(self) -> str:
        canonical = {
            "source": [self.source.kind, str(self.source.id)],
            "destination": [self.destination.kind, str(self.destination.id)],
            "entries": sorted((entry.kind, str(entry.id)) for entry in self.entries),
            "notes": self.notes,
        }
        return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()


class TransferService:
    def __init__(
        self, session: AsyncSession, actor: ActorContext, workspace_id: UUID, events: TransferEvents
    ):
        self.session = session
        self.actor = actor
        self.workspace_id = workspace_id
        self.events = events

    async def authorize(self, *, writing: bool = False) -> None:
        if self.actor.workspace_id != self.workspace_id:
            raise TransferAccessDenied("Workspace access denied")
        membership = select(WorkspaceMembership.role).where(
            WorkspaceMembership.workspace_id == self.workspace_id,
            WorkspaceMembership.user_id == self.actor.user_id,
        )
        role = await self.session.scalar(
            membership.with_for_update(read=True) if writing else membership
        )
        if role != WorkspaceRole.OWNER:
            raise TransferAccessDenied("Workspace owner access is required for transfers")
        if writing:
            # Serialize transfer writes and container nesting changes in this workspace.
            await lock_workspace_location_writes(self.session, self.workspace_id)

    async def actor_snapshot(self) -> dict:
        user = await self.session.get(User, self.actor.user_id)
        if user is None:
            raise TransferAccessDenied("Workspace access denied")
        return {"id": str(user.id), "name": user.display_name, "client": self.actor.client}

    async def read(self, transfer_id: UUID) -> InventoryTransfer:
        transfer = await self.session.scalar(
            select(InventoryTransfer).where(
                InventoryTransfer.workspace_id == self.workspace_id,
                InventoryTransfer.id == transfer_id,
            )
        )
        if transfer is None:
            raise TransferNotFound("Transfer not found")
        return transfer

    async def list(
        self, status: TransferStatus | None, offset: int = 0, limit: int = 50
    ) -> list[InventoryTransfer]:
        await self.authorize()
        query = select(InventoryTransfer).where(InventoryTransfer.workspace_id == self.workspace_id)
        if status:
            query = query.where(InventoryTransfer.status == status)
        return list(
            await self.session.scalars(
                query.order_by(InventoryTransfer.created_at.desc(), InventoryTransfer.id.desc())
                .offset(offset)
                .limit(limit)
            )
        )

    async def get(self, transfer_id: UUID) -> InventoryTransfer:
        await self.authorize()
        return await self.read(transfer_id)

    async def validate(self, draft: DraftTransfer) -> tuple[dict, dict, list[dict]]:
        if len(draft.entries) > 200 or len(set(draft.entries)) != len(draft.entries):
            raise TransferConflict("Choose up to 200 distinct items or containers")
        inventory = await TransferInventory.load(self.session, self.workspace_id)
        contents = inventory.selected_contents(draft.source, draft.destination, draft.entries)
        return (
            draft.source.snapshot(inventory.label(draft.source)),
            draft.destination.snapshot(inventory.label(draft.destination)),
            contents,
        )

    async def save(self, transfer: InventoryTransfer, action: TransferAction) -> InventoryTransfer:
        await self.session.flush()
        await self.session.refresh(transfer)
        await self.session.commit()
        await self.events.publish(
            self.workspace_id,
            entity="transfer",
            action=action,
            entity_id=transfer.id,
            source=self.actor.client,
            event_type=f"transfer.{action}",
            details={"actor_user_id": str(self.actor.user_id), "revision": str(transfer.revision)},
        )
        if action == "completed":
            # Clients before transfer events refresh their inventory through this event.
            await self.events.publish(
                self.workspace_id,
                entity="transfer",
                action="completed",
                entity_id=transfer.id,
                source=self.actor.client,
                event_type="inventory.changed",
                details={},
            )
        return transfer

    async def create(self, operation_id: UUID, draft: DraftTransfer) -> InventoryTransfer:
        await self.authorize(writing=True)
        existing = await self.session.scalar(
            select(InventoryTransfer).where(
                InventoryTransfer.workspace_id == self.workspace_id,
                InventoryTransfer.operation_id == operation_id,
            )
        )
        digest = draft.digest()
        if existing:
            if existing.creation_digest != digest or existing.created_by["id"] != str(
                self.actor.user_id
            ):
                raise TransferConflict("This operation ID was already used for another transfer")
            return existing
        source, destination, contents = await self.validate(draft)
        transfer = InventoryTransfer(
            workspace_id=self.workspace_id,
            operation_id=operation_id,
            creation_digest=digest,
            source=source,
            destination=destination,
            contents=contents,
            notes=draft.notes,
            created_by=await self.actor_snapshot(),
        )
        self.session.add(transfer)
        return await self.save(transfer, "created")

    async def edit(
        self, transfer_id: UUID, revision: int, draft: DraftTransfer
    ) -> InventoryTransfer:
        await self.authorize(writing=True)
        transfer = await self.read(transfer_id)
        self.require_pending(transfer, revision)
        transfer.source, transfer.destination, transfer.contents = await self.validate(draft)
        transfer.notes = draft.notes
        transfer.revision += 1
        return await self.save(transfer, "updated")

    @staticmethod
    def require_pending(transfer: InventoryTransfer, revision: int) -> None:
        if transfer.status != "pending":
            raise TransferConflict("Only pending transfers can be changed")
        if transfer.revision != revision:
            raise TransferConflict("This transfer changed. Reload it before trying again.")

    async def close(
        self,
        transfer_id: UUID,
        revision: int,
        status: Literal["completed", "cancelled"],
    ) -> InventoryTransfer:
        await self.authorize(writing=True)
        transfer = await self.read(transfer_id)
        if transfer.status == status:
            return transfer
        self.require_pending(transfer, revision)
        try:
            if status == "completed":
                if not transfer.contents:
                    raise TransferConflict("Add at least one item or container before completing")
                source = Location.from_snapshot(transfer.source)
                destination = Location.from_snapshot(transfer.destination)
                entries = [Entry(entry["kind"], UUID(entry["id"])) for entry in transfer.contents]
                inventory = await TransferInventory.load(self.session, self.workspace_id)
                transfer.contents = inventory.selected_contents(source, destination, entries)
                transfer.source = source.snapshot(inventory.label(source))
                transfer.destination = destination.snapshot(inventory.label(destination))
                transfer.carried_contents = await inventory.relocate(
                    self.session, source, destination, entries
                )
                transfer.completed_at = datetime.now(UTC)
            else:
                transfer.cancelled_at = datetime.now(UTC)
            transfer.closed_by = await self.actor_snapshot()
            transfer.status = status
            transfer.revision += 1
            return await self.save(transfer, status)
        except Exception:
            await self.session.rollback()
            raise
