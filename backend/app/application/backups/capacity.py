from collections.abc import Iterator
from contextlib import contextmanager
from errno import EDQUOT, ENOSPC
from pathlib import Path
from shutil import disk_usage

from app.application.backups.errors import BackupCapacityError

WORKSPACE_RESERVE = 512 * 1024**2


def require_workspace_space(path: Path, operation: str, additional_bytes: int = 0) -> None:
    required = WORKSPACE_RESERVE + additional_bytes
    available = disk_usage(path).free
    if available < required:
        raise BackupCapacityError(
            f"{operation} needs {required:,} free bytes in its staging filesystem. "
            f"{available:,} bytes are available."
        )


@contextmanager
def report_capacity_errors(operation: str) -> Iterator[None]:
    try:
        yield
    except OSError as error:
        if error.errno not in (ENOSPC, EDQUOT):
            raise
        raise BackupCapacityError(
            f"{operation} ran out of space or exceeded a filesystem quota while writing."
        ) from error
