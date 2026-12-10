from __future__ import annotations

import os
import secrets
import shutil
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from app.application.backups.errors import BackupDestinationUnavailable, BackupProviderError
from app.application.backups.models import ARTIFACT_SUFFIX, StorageCapacity, StoredBackup
from app.infrastructure.backups.local_config import (
    DESTINATION_MARKER,
    DESTINATION_MISMATCH,
    LocalDestinationConfig,
    read_destination_id,
)


class LocalBackupProvider:
    """Stores finalized artifacts in a directory pinned for each operation."""

    def __init__(self, root: str | Path, *, config: LocalDestinationConfig | None = None) -> None:
        self.root = Path(root).expanduser().resolve()
        self.config = config

    @classmethod
    def from_config(cls, config: LocalDestinationConfig | None, default_root: str | Path) -> LocalBackupProvider:
        return cls(config.path if config else default_root, config=config)

    @contextmanager
    def _directory(self) -> Iterator[int]:
        try:
            fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as error:
            if self.config:
                raise BackupDestinationUnavailable(DESTINATION_MISMATCH) from error
            raise BackupProviderError(f"Backup destination is missing or not mounted: {self.root}") from error
        try:
            if self.config:
                if not self.config.destination_id:
                    raise BackupDestinationUnavailable("Re-register this local backup destination to verify its identity.")
                try:
                    identifier = read_destination_id(fd)
                except (OSError, ValueError) as error:
                    raise BackupDestinationUnavailable(DESTINATION_MISMATCH) from error
                if identifier != self.config.destination_id:
                    raise BackupDestinationUnavailable(DESTINATION_MISMATCH)
            yield fd
        finally:
            os.close(fd)

    def uses_same_filesystem(self, path: Path) -> bool | None:
        try:
            with self._directory() as directory:
                if path.is_dir():
                    return os.fstat(directory).st_dev == path.stat().st_dev
        except (BackupProviderError, OSError):
            pass
        return None

    def storage_capacity(self) -> StorageCapacity | None:
        try:
            return self.require_capacity()
        except (BackupProviderError, OSError):
            return None

    def require_capacity(self) -> StorageCapacity:
        with self._directory() as directory:
            self._require_writable(directory)
            usage = shutil.disk_usage(directory)
        return StorageCapacity(usage.total, usage.used, usage.free)

    @staticmethod
    def _require_writable(directory: int) -> None:
        if os.fstatvfs(directory).f_flag & os.ST_RDONLY or not os.access(".", os.W_OK, dir_fd=directory):
            raise BackupDestinationUnavailable("The local backup destination is read-only. Check the drive permissions.")

    @staticmethod
    def _check_key(key: str) -> None:
        if not key or key in {".", "..", DESTINATION_MARKER} or Path(key).name != key:
            raise BackupProviderError("Backup key must be a filename")

    @staticmethod
    def _metadata(key: str, metadata: os.stat_result) -> StoredBackup:
        return StoredBackup(
            key=key, size=metadata.st_size,
            modified_at=datetime.fromtimestamp(metadata.st_mtime, tz=UTC),
        )

    def store(self, source: Path, key: str) -> StoredBackup:
        self._check_key(key)
        with self._directory() as directory:
            self._require_writable(directory)
            try:
                if shutil.disk_usage(directory).free < source.stat().st_size:
                    raise BackupProviderError("Insufficient space at backup destination")
                temporary = f".{secrets.token_hex(16)}.incomplete"
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
                try:
                    with os.fdopen(fd, "wb") as output_file, source.open("rb") as input_file:
                        shutil.copyfileobj(input_file, output_file, length=1024 * 1024)
                        output_file.flush()
                        os.fsync(output_file.fileno())
                        metadata = os.fstat(output_file.fileno())
                    os.replace(temporary, key, src_dir_fd=directory, dst_dir_fd=directory)
                    os.fsync(directory)
                finally:
                    try:
                        os.unlink(temporary, dir_fd=directory)
                    except FileNotFoundError:
                        pass
                return self._metadata(key, metadata)
            except OSError as error:
                raise BackupProviderError(f"Could not store local backup: {error.strerror or error}") from error

    def list(self) -> list[StoredBackup]:
        with self._directory() as directory:
            self._require_writable(directory)
            entries = []
            try:
                for key in os.listdir(directory):
                    if not key.endswith(ARTIFACT_SUFFIX):
                        continue
                    try:
                        metadata = os.stat(key, dir_fd=directory, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if stat.S_ISREG(metadata.st_mode):
                        entries.append(self._metadata(key, metadata))
            except OSError as error:
                raise BackupProviderError("Could not list local backups.") from error
        return sorted(entries, key=lambda entry: (entry.modified_at, entry.key), reverse=True)

    def retrieve(self, key: str, destination: Path) -> Path:
        self._check_key(key)
        with self._directory() as directory:
            try:
                fd = os.open(key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            except FileNotFoundError as error:
                raise BackupProviderError(f"Backup does not exist: {key}") from error
            except OSError as error:
                raise BackupProviderError("Could not open local backup.") from error
            try:
                with os.fdopen(fd, "rb") as source:
                    if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                        raise BackupProviderError("Backup must be a regular file")
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as target:
                        temporary = Path(target.name)
                        try:
                            shutil.copyfileobj(source, target)
                            target.flush()
                            os.fsync(target.fileno())
                            os.replace(temporary, destination)
                        finally:
                            temporary.unlink(missing_ok=True)
            except OSError as error:
                raise BackupProviderError(f"Could not retrieve local backup: {error.strerror or error}") from error
        return destination

    def delete(self, key: str) -> None:
        self._check_key(key)
        with self._directory() as directory:
            try:
                if not stat.S_ISREG(os.stat(key, dir_fd=directory, follow_symlinks=False).st_mode):
                    raise BackupProviderError("Backup must be a regular file")
                os.unlink(key, dir_fd=directory)
                os.fsync(directory)
            except FileNotFoundError as error:
                raise BackupProviderError(f"Backup does not exist: {key}") from error
            except OSError as error:
                raise BackupProviderError(f"Could not delete local backup: {error.strerror or error}") from error
