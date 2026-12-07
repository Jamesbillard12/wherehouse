from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class InventoryTransfer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "inventory_transfers"
    __table_args__ = (
        UniqueConstraint("workspace_id", "operation_id", name="uq_transfer_workspace_operation"),
        CheckConstraint(
            "status IN ('pending', 'completed', 'cancelled')", name="ck_transfer_status"
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    operation_id: Mapped[UUID]
    creation_digest: Mapped[str] = mapped_column(String(64))
    source: Mapped[dict] = mapped_column(JSON)
    destination: Mapped[dict] = mapped_column(JSON)
    contents: Mapped[list[dict]] = mapped_column(JSON)
    carried_contents: Mapped[list[dict]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    revision: Mapped[int] = mapped_column(default=1)
    notes: Mapped[str] = mapped_column(Text)
    created_by: Mapped[dict] = mapped_column(JSON)
    closed_by: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
