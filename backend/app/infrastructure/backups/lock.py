from __future__ import annotations

import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def appliance_backup_lock(data_dir: Path, *, enabled: bool) -> Iterator[None]:
    """Coordinate a manual backup with the appliance's scheduled backup worker."""
    if not enabled:
        yield
        return

    with (data_dir / "config" / "backup-run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
