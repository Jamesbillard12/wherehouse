"""Read the appliance's selected CUPS label queue."""

import re
from pathlib import Path

DEFAULT_QUEUE = "wherehouse-labels"
RASTER_QUEUE = "wherehouse-labels-raster"
QUEUE_FILE = Path("/etc/wherehouse-label-queue")
QUEUE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,126}")


def selected_queue(path: Path | None = None) -> str:
    try:
        queue = (path or QUEUE_FILE).read_text().strip()
    except FileNotFoundError:
        return DEFAULT_QUEUE
    if not QUEUE_NAME.fullmatch(queue) or queue == RASTER_QUEUE:
        raise ValueError("Invalid label printer selection")
    return queue
