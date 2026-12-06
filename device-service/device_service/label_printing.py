"""Print one canonical QR label through the appliance's configured CUPS queue."""

import asyncio
import os
import re
import sqlite3
from base64 import b64encode
from contextlib import closing, suppress
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from .brother_cutting import CutSettings
from .brother_raster import HEAD_DOTS, RasterStock, encode_raster_job, raster_stock
from .cups import CupsDiscoveryProvider
from .discovery import ConnectionType, DiscoveryUnavailable, device_payload
from .label_layout import Label, LabelMedia, label_drawing, preview_png, render_pdf
from .print_capabilities import PrinterCapabilities, ipp_attributes, printer_capabilities
from .printer_preferences import DEFAULT_QUEUE as QUEUE
from .printer_preferences import RASTER_QUEUE, selected_queue

CUPS_SOCKET = "/run/cups/cups.sock"
READY_TEST = Path(__file__).with_name("printer-ready.test")
QR_PAYLOAD = re.compile(r"wherehouse://identify/v1/idn_[A-Za-z0-9_-]{1,60}")
OPERATION_ID = re.compile(r"[0-9a-f]{64}")
MAX_LABELS = 25


async def command(*arguments: str, timeout: float) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        *arguments,
        env={**os.environ, "LC_ALL": "C"},
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(timeout):
            output, _ = await process.communicate()
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.communicate()
    return process.returncode, output.decode(errors="replace")


def raster_media(stock: RasterStock) -> LabelMedia:
    scale = 72 / 300
    return LabelMedia(stock.printable_width * scale, stock.rows * scale)


def render_raster_labels(
    labels: tuple[Label, ...], destination: Path, stock: RasterStock, cutting: CutSettings
) -> None:
    from PIL import Image
    from reportlab.graphics import renderPM

    media = raster_media(stock)
    pages = []
    for label in labels:
        image = renderPM.drawToPIL(label_drawing(label, media), dpi=300).convert("L")
        image = image.point(lambda value: 255 if value < 128 else 0, mode="1")
        page = Image.new("1", (HEAD_DOTS, stock.rows))
        page.paste(image, (HEAD_DOTS - stock.right_margin - stock.printable_width, 0))
        pages.append(page.transpose(Image.Transpose.FLIP_LEFT_RIGHT).tobytes())
    destination.write_bytes(encode_raster_job(pages, stock, cutting))


def queue_uri(output: str, queue: str) -> str | None:
    match = re.search(rf"^device for {re.escape(queue)}: (\S+)$", output, re.MULTILINE)
    return match.group(1) if match else None


async def queue_capabilities(queue: str = QUEUE) -> tuple[str, PrinterCapabilities | None]:
    code, output = await command(
        "lpstat", "-h", CUPS_SOCKET, "-p", queue, "-a", queue, "-v", queue, timeout=2
    )
    if code != 0:
        code, status = await command("lpstat", "-h", CUPS_SOCKET, "-r", timeout=2)
        readiness = (
            "not_configured" if code == 0 and "scheduler is running" in status else "unavailable"
        )
        return readiness, None
    if not re.search(
        rf"^printer {re.escape(queue)} (?:is idle|is ready|now printing)\b", output, re.MULTILINE
    ) or not re.search(rf"^{re.escape(queue)} accepting requests\b", output, re.MULTILINE):
        return "offline", None
    endpoint = queue_uri(output, queue)
    uri = urlsplit(endpoint or "")
    attributes = {}
    if uri.scheme in {"ipp", "ipps"} and uri.hostname and uri.username is None:
        try:
            code, response = await command(
                "ipptool", "-X", "-T", "3", endpoint, str(READY_TEST), timeout=4
            )
        except TimeoutError:
            return "offline", None
        if code != 0:
            return "offline", None
        attributes = ipp_attributes(response)
    elif uri.scheme != "usb":
        return "not_configured", None

    # This is the local scheduler's read-only PPD URL. CUPS cups-files.conf
    # permissions stay unchanged, and the service never opens printer config files.
    code, ppd = await command(
        "curl",
        "-fsS",
        "--unix-socket",
        CUPS_SOCKET,
        f"http://localhost/printers/{queue}.ppd",
        timeout=2,
    )
    capabilities = printer_capabilities(ppd if code == 0 else "", attributes)
    if capabilities.media is None and not (
        queue == QUEUE
        and capabilities.brother_raster
        and os.environ.get("WHEREHOUSE_LABEL_RASTER_STOCK")
    ):
        return "not_configured", None
    return "ready", capabilities


async def raster_queue_ready() -> bool:
    code, output = await command(
        "lpstat", "-h", CUPS_SOCKET, "-v", f"{QUEUE},{RASTER_QUEUE}", timeout=2
    )
    if code != 0:
        return False
    ipp = urlsplit(queue_uri(output, QUEUE) or "")
    raw = urlsplit(queue_uri(output, RASTER_QUEUE) or "")
    return (
        ipp.scheme in {"ipp", "ipps"}
        and bool(ipp.hostname)
        and raw.scheme == "socket"
        and raw.username is None
        and raw.port in {None, 9100}
        and not (raw.path or raw.query or raw.fragment)
        and ipp.hostname.rstrip(".") == (raw.hostname or "").rstrip(".")
    )


def existing_result(db: sqlite3.Connection, operation_id: str, fingerprint: str) -> dict | None:
    row = db.execute(
        "SELECT fingerprint, job_id FROM submissions WHERE operation_id = ?", (operation_id,)
    ).fetchone()
    if row is None:
        return None
    if row[0] != fingerprint:
        return {"status": "conflict"}
    if row[1] is None:
        return {"status": "uncertain"}
    return {"status": "queued", "jobId": row[1]}


async def discovery_result(status: str) -> dict:
    try:
        devices = await CupsDiscoveryProvider(server=CUPS_SOCKET, timeout=6).discover()
    except (DiscoveryUnavailable, TimeoutError):
        return {"status": status, "discoveryAvailable": False, "devices": []}
    return {
        "status": status,
        "discoveryAvailable": True,
        "devices": [
            device_payload(device)
            for device in devices
            if device.connection_type is ConnectionType.Network
        ],
    }


def valid_label(label: Label) -> bool:
    return (
        QR_PAYLOAD.fullmatch(label.payload) is not None
        and len(label.name) <= 300
        and len(label.code) <= 100
    )


async def preview_label(label: Label) -> dict:
    if not valid_label(label):
        return {"status": "invalid"}
    queue = selected_queue()
    readiness, capabilities = await queue_capabilities(queue)
    if capabilities is None:
        return {"status": readiness}
    stock_name = os.environ.get("WHEREHOUSE_LABEL_RASTER_STOCK") if queue == QUEUE else None
    if stock_name:
        if not capabilities.brother_raster or not await raster_queue_ready():
            return {"status": "unavailable"}
        media = raster_media(raster_stock(stock_name))
    else:
        media = capabilities.media
    if media is None:
        return {"status": "not_configured"}
    return {"status": "ready", "png": b64encode(preview_png(label, media)).decode("ascii")}


async def print_labels(operation_id: str, labels: tuple[Label, ...], ledger: Path) -> dict:
    if (
        not OPERATION_ID.fullmatch(operation_id)
        or not 1 <= len(labels) <= MAX_LABELS
        or not all(valid_label(label) for label in labels)
    ):
        return {"status": "invalid"}
    # All metadata is re-resolved on every retry. Keep the original operation
    # fingerprint so retries across label edits or host upgrades cannot resubmit.
    fingerprint = sha256(
        "\n".join(
            f"compact:{label.payload}" if label.compact else label.payload for label in labels
        ).encode()
    ).hexdigest()
    with closing(sqlite3.connect(ledger, timeout=0.25)) as db:
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS submissions "
                "(operation_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, job_id TEXT)"
            )
        if result := existing_result(db, operation_id, fingerprint):
            return result

        queue = selected_queue()
        try:
            readiness, capabilities = await queue_capabilities(queue)
        except (OSError, TimeoutError):
            readiness, capabilities = "unavailable", None
        if capabilities is None:
            return await discovery_result(readiness)

        cutting = CutSettings.from_environment()
        stock_name = os.environ.get("WHEREHOUSE_LABEL_RASTER_STOCK") if queue == QUEUE else None
        with TemporaryDirectory() as directory:
            if stock_name:
                if not capabilities.brother_raster or not await raster_queue_ready():
                    return {"status": "unavailable"}
                queue = RASTER_QUEUE
                options = ("-o", "raw")
                path = Path(directory) / "labels.raster"
                render_raster_labels(labels, path, raster_stock(stock_name), cutting)
            else:
                if capabilities.media is None:
                    return {"status": "not_configured"}
                options = ("-o", "print-scaling=none", *capabilities.cut_options(cutting))
                path = Path(directory) / "label.pdf"
                render_pdf(labels, capabilities.media, path)
            with db:
                claimed = db.execute(
                    "INSERT OR IGNORE INTO submissions(operation_id, fingerprint) VALUES (?, ?)",
                    (operation_id, fingerprint),
                ).rowcount
            if not claimed:
                return existing_result(db, operation_id, fingerprint) or {"status": "uncertain"}

            # The claim is durable before CUPS sees the job. An interrupted or ambiguous
            # submission can be queried with the same ID without sending a second label.
            try:
                code, output = await command(
                    "lp",
                    "-h",
                    CUPS_SOCKET,
                    "-d",
                    queue,
                    "-n",
                    "1",
                    "-t",
                    "WhereHouse QR label",
                    "-o",
                    "job-sheets=none",
                    *options,
                    str(path),
                    timeout=5,
                )
            except (OSError, TimeoutError):
                return {"status": "uncertain"}
            match = (
                re.search(rf"request id is ({re.escape(queue)}-[0-9]+)\b", output)
                if code == 0
                else None
            )
            if match is None:
                return {"status": "uncertain"}
            job_id = match.group(1)
            try:
                with db:
                    db.execute(
                        "UPDATE submissions SET job_id = ? WHERE operation_id = ?",
                        (job_id, operation_id),
                    )
            except sqlite3.Error:
                return {"status": "uncertain"}
            return {"status": "queued", "jobId": job_id}
