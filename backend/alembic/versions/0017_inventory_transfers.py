"""Store inventory transfer lifecycle, attribution and location snapshots."""

import sqlalchemy as sa

from alembic import op

revision = "0017_inventory_transfers"
down_revision = "0016_checkout_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "inventory_transfers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.Column("creation_digest", sa.String(64), nullable=False),
        sa.Column("source", sa.JSON(), nullable=False),
        sa.Column("destination", sa.JSON(), nullable=False),
        sa.Column("contents", sa.JSON(), nullable=False),
        sa.Column("carried_contents", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.JSON(), nullable=False),
        sa.Column("closed_by", sa.JSON()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("workspace_id", "operation_id", name="uq_transfer_workspace_operation"),
        sa.CheckConstraint(
            "status IN ('pending', 'completed', 'cancelled')", name="ck_transfer_status"
        ),
    )
    op.create_index("ix_inventory_transfers_workspace_id", "inventory_transfers", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("inventory_transfers")
