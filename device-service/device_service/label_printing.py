"""Print one canonical QR label through the appliance's configured CUPS queue."""

import asyncio
import os
import re
import sqlite3
from contextlib import closing, suppress
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from .brother_cutting import CutSettings
from .brother_raster import HEAD_DOTS, RasterStock, encode_raster_job, raster_stock
from .cups import CupsDiscoveryProvider
from .discovery import ConnectionType, DiscoveryUnavailable, device_payload

QUEUE = "wherehouse-labels"
RASTER_QUEUE = "wherehouse-labels-raster"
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


def qr_drawing(payload: str):
    # ReportLab is supplied by the appliance OS. Discovery has no rendering dependency.
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.units import mm

    size = 22 * mm
    image = Drawing(size, size)
    image.add(QrCodeWidget(payload, barWidth=size, barHeight=size, barBorder=4))
    return image


def render_labels(payloads: tuple[str, ...], destination: Path) -> None:
    from reportlab.graphics import renderPDF
    from reportlab.pdfgen.canvas import Canvas

    first_page = qr_drawing(payloads[0])
    document = Canvas(str(destination), pagesize=(first_page.width, first_page.height))
    document.setTitle("WhereHouse QR label")
    for index, payload in enumerate(payloads):
        renderPDF.draw(first_page if index == 0 else qr_drawing(payload), document, 0, 0)
        document.showPage()
    document.save()


def render_label(payload: str, destination: Path) -> None:
    render_labels((payload,), destination)


def render_raster_labels(
    payloads: tuple[str, ...], destination: Path, stock: RasterStock, cutting: CutSettings
) -> None:
    from PIL import Image
    from reportlab.graphics import renderPM

    pages = []
    for payload in payloads:
        qr = renderPM.drawToPIL(qr_drawing(payload), dpi=300).convert("L")
        if qr.width > stock.printable_width or qr.height > stock.rows:
            raise ValueError("The QR code does not fit the configured Brother stock")
        qr = qr.point(lambda value: 255 if value < 128 else 0, mode="1")
        page = Image.new("1", (HEAD_DOTS, stock.rows))
        left = HEAD_DOTS - stock.right_margin - (stock.printable_width + qr.width) // 2
        page.paste(qr, (left, (stock.rows - qr.height) // 2))
        pages.append(page.transpose(Image.Transpose.FLIP_LEFT_RIGHT).tobytes())
    destination.write_bytes(encode_raster_job(pages, stock, cutting))


def queue_uri(output: str, queue: str) -> str | None:
    match = re.search(rf"^device for {queue}: (\S+)$", output, re.MULTILINE)
    return match.group(1) if match else None


async def queue_readiness() -> str:
    code, output = await command(
        "lpstat", "-h", CUPS_SOCKET, "-p", QUEUE, "-a", QUEUE, "-v", QUEUE, timeout=2
    )
    if code != 0:
        code, status = await command("lpstat", "-h", CUPS_SOCKET, "-r", timeout=2)
        return "not_configured" if code == 0 and "scheduler is running" in status else "unavailable"
    if not re.search(
        rf"^printer {QUEUE} (?:is idle|is ready|now printing)\b", output, re.MULTILINE
    ):
        return "offline"
    if not re.search(rf"^{QUEUE} accepting requests\b", output, re.MULTILINE):
        return "offline"
    endpoint = queue_uri(output, QUEUE)
    if endpoint is None:
        return "not_configured"
    uri = urlsplit(endpoint)
    if uri.scheme not in {"ipp", "ipps"} or not uri.hostname or uri.username is not None:
        return "not_configured"
    try:
        code, _ = await command("ipptool", "-q", "-T", "3", endpoint, str(READY_TEST), timeout=4)
    except TimeoutError:
        return "offline"
    return "ready" if code == 0 else "offline"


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
            and device.manufacturer == "Brother"
            and device.model in {"QL-820NWB", "QL-820NWBC"}
        ],
    }


async def print_label(operation_id: str, payload: str, ledger: Path) -> dict:
    return await print_labels(operation_id, (payload,), ledger)


async def print_labels(operation_id: str, payloads: tuple[str, ...], ledger: Path) -> dict:
    if (
        not OPERATION_ID.fullmatch(operation_id)
        or not 1 <= len(payloads) <= MAX_LABELS
        or not all(QR_PAYLOAD.fullmatch(payload) for payload in payloads)
    ):
        return {"status": "invalid"}
    fingerprint = sha256("\n".join(payloads).encode()).hexdigest()
    with closing(sqlite3.connect(ledger, timeout=0.25)) as db:
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS submissions "
                "(operation_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, job_id TEXT)"
            )
        if result := existing_result(db, operation_id, fingerprint):
            return result

        try:
            readiness = await queue_readiness()
        except (OSError, TimeoutError):
            readiness = "unavailable"
        if readiness != "ready":
            return await discovery_result(readiness)

        cutting = CutSettings.from_environment()
        stock_name = os.environ.get("WHEREHOUSE_LABEL_RASTER_STOCK")
        with TemporaryDirectory() as directory:
            if stock_name:
                if not await raster_queue_ready():
                    return {"status": "unavailable"}
                queue = RASTER_QUEUE
                options = ("-o", "raw")
                path = Path(directory) / "labels.raster"
                render_raster_labels(payloads, path, raster_stock(stock_name), cutting)
            else:
                queue = QUEUE
                options = ("-o", "print-scaling=none", *cutting.ipp_options())
                path = Path(directory) / "label.pdf"
                if len(payloads) == 1:
                    render_label(payloads[0], path)
                else:
                    render_labels(payloads, path)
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
            match = re.search(rf"request id is ({queue}-[0-9]+)\b", output) if code == 0 else None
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
