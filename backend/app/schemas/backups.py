from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class StorageCapacityRead(BaseModel):
    total_bytes: int
    used_bytes: int
    free_bytes: int


class BackupDestinationStatusRead(BaseModel):
    kind: Literal["local", "remote"]
    provider: str
    display_name: str
    state: Literal["not_configured", "connected", "needs_attention", "unavailable"]
    configured: bool
    needs_attention: bool
    last_successful_backup_at: datetime | None
    management: Literal["web", "cli"]
    message: str | None
    capacity: StorageCapacityRead | None = None
    shares_primary_filesystem: bool | None = None


class BackupStatusRead(BaseModel):
    scope: Literal["instance"]
    overall: Literal["protected", "backup_due", "needs_attention", "no_backup_configured"]
    destinations: list[BackupDestinationStatusRead]


class BackupHistoryEntry(BaseModel):
    key: str
    stored_at: datetime | None
    size: int
