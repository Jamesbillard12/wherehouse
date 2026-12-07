from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.application.transfers.capabilities import DraftTransfer, TransferStatus
from app.application.transfers.inventory import Entry, Location


class TransferLocation(BaseModel):
    kind: Literal["area", "zone", "container"]
    id: UUID


class TransferEntry(BaseModel):
    kind: Literal["item", "container"]
    id: UUID


class TransferDraft(BaseModel):
    source: TransferLocation
    destination: TransferLocation
    entries: list[TransferEntry] = Field(default_factory=list, max_length=200)
    notes: str = Field(default="", max_length=2000)

    def command(self) -> DraftTransfer:
        return DraftTransfer(
            source=Location(self.source.kind, self.source.id),
            destination=Location(self.destination.kind, self.destination.id),
            entries=[Entry(entry.kind, entry.id) for entry in self.entries],
            notes=self.notes.strip(),
        )


class TransferCreate(TransferDraft):
    operation_id: UUID


class TransferRevision(BaseModel):
    revision: int = Field(ge=1)


class TransferUpdate(TransferDraft, TransferRevision):
    pass


class TransferLocationSnapshot(TransferLocation):
    label: str


class TransferEntrySnapshot(TransferEntry):
    name: str
    code: str
    quantity: str | None = None
    unit: str | None = None


class CarriedTransferEntry(TransferEntrySnapshot):
    source_label: str
    destination_label: str


class TransferActor(BaseModel):
    id: UUID
    name: str
    client: str


class TransferRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    source: TransferLocationSnapshot
    destination: TransferLocationSnapshot
    contents: list[TransferEntrySnapshot]
    carried_contents: list[CarriedTransferEntry]
    status: TransferStatus
    revision: int
    notes: str
    created_by: TransferActor
    closed_by: TransferActor | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    cancelled_at: datetime | None
