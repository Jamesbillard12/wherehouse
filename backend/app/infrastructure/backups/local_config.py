from __future__ import annotations

import json
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from app.application.backups.errors import BackupProviderError

DESTINATION_MARKER = ".wherehouse-backup-destination"
DESTINATION_MISMATCH = "Reconnect or re-register the configured local backup destination."


def read_destination_id(directory: int) -> str:
    marker = os.open(DESTINATION_MARKER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        if not stat.S_ISREG(os.fstat(marker).st_mode):
            raise ValueError("Expected a regular destination marker")
        return UUID(os.read(marker, 64).decode("ascii").strip()).hex
    finally:
        os.close(marker)


def register_destination(path: Path) -> str:
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            return read_destination_id(directory)
        except FileNotFoundError:
            identifier = uuid4().hex
            marker = os.open(
                DESTINATION_MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory,
            )
            try:
                with os.fdopen(marker, "w") as handle:
                    handle.write(identifier + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.fsync(directory)
            except OSError:
                os.unlink(DESTINATION_MARKER, dir_fd=directory)
                raise
            return identifier
    finally:
        os.close(directory)


@dataclass(frozen=True)
class LocalDestinationConfig:
    path: Path
    label: str
    destination_id: str | None = None


class LocalDestinationStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser().resolve()

    def load(self) -> LocalDestinationConfig | None:
        if not self.path.is_file():
            return None
        try:
            payload = json.loads(self.path.read_text())
            destination = Path(payload["path"]).expanduser().resolve()
            label = str(payload.get("label") or "External storage").strip()
            identifier = payload.get("destination_id")
            if identifier is not None:
                identifier = UUID(str(identifier)).hex
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise BackupProviderError(
                "Local backup destination configuration is invalid"
            ) from error
        return LocalDestinationConfig(destination, label, identifier)

    def save(self, destination: str | Path, label: str) -> LocalDestinationConfig:
        resolved = Path(destination).expanduser().resolve()
        display_label = label.strip()
        if not display_label:
            raise BackupProviderError("Local backup destination label is required")
        self.validate(resolved)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".incomplete")
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(descriptor, "w") as handle:
                    identifier = register_destination(resolved)
                    json.dump({"path": str(resolved), "label": display_label, "destination_id": identifier}, handle)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, self.path)
            finally:
                temporary.unlink(missing_ok=True)
        except (OSError, ValueError) as error:
            raise BackupProviderError(
                "Local backup destination configuration could not be saved"
            ) from error
        return LocalDestinationConfig(resolved, display_label, identifier)

    @staticmethod
    def validate(destination: Path) -> int:
        if not destination.is_dir():
            raise BackupProviderError(
                f"Backup destination is missing or not mounted: {destination}"
            )
        if not os.access(destination, os.W_OK):
            raise BackupProviderError(f"Backup destination is not writable: {destination}")
        return shutil.disk_usage(destination).free
