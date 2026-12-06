"""List supported CUPS queues and add discovered driverless IPP printers."""

import argparse
import asyncio
import json
import os
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from .label_printing import CUPS_SOCKET, READY_TEST, command, queue_uri
from .print_capabilities import ipp_attributes
from .printer_preferences import QUEUE_FILE, QUEUE_NAME, RASTER_QUEUE, selected_queue

IPP_SCHEMES = {"ipp", "ipps"}


@dataclass(frozen=True)
class PrinterOption:
    id: str
    name: str
    uri: str
    queue: str | None = None

    def payload(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "connectionType": "Usb" if self.uri.startswith("usb:") else "Network",
            "configured": self.queue is not None,
        }


def printer_uri(value: str, schemes: set[str]) -> bool:
    if not value or any(character.isspace() or ord(character) < 32 for character in value):
        return False
    try:
        parts = urlsplit(value)
        return (
            parts.scheme in schemes
            and bool(parts.hostname)
            and parts.username is None
            and parts.port != 0
            and not parts.fragment
        )
    except ValueError:
        return False


async def configured_printers() -> list[PrinterOption]:
    code, output = await command("lpstat", "-h", CUPS_SOCKET, "-v", timeout=2)
    if code != 0:
        running, response = await command("lpstat", "-h", CUPS_SOCKET, "-r", timeout=1)
        if running != 0 or "scheduler is running" not in response:
            raise RuntimeError("CUPS is unavailable")
        return []

    names = {}
    try:
        _, descriptions = await command("lpstat", "-h", CUPS_SOCKET, "-l", "-p", timeout=2)
    except TimeoutError:
        descriptions = ""
    queue = None
    for line in descriptions.splitlines():
        if match := re.match(r"^printer (\S+)", line):
            queue = match[1]
        elif queue and line.strip().startswith("Description:"):
            names[queue] = line.strip().removeprefix("Description:").strip()[:128]
    printers = []
    for line in output.splitlines():
        if match := re.fullmatch(r"device for (\S+): (\S+)", line):
            queue, uri = match.groups()
            if (
                QUEUE_NAME.fullmatch(queue)
                and queue != RASTER_QUEUE
                and printer_uri(uri, IPP_SCHEMES | {"usb"})
            ):
                printers.append(
                    PrinterOption(f"queue:{queue}", names.get(queue) or queue, uri, queue)
                )
    return printers


async def network_printers() -> list[PrinterOption]:
    code, output = await command(
        "ippfind",
        "-T",
        "3",
        "_ipp._tcp.local.",
        "_ipps._tcp.local.",
        "--remote",
        "--exec",
        "/usr/bin/printf",
        "%s\t%s\n",
        "{service_name}",
        "{service_uri}",
        ";",
        timeout=4,
    )
    if code not in (0, 1):
        raise RuntimeError("Network printer discovery is unavailable")
    options = {}
    for line in output.splitlines():
        name, separator, uri = line.rpartition("\t")
        if separator and printer_uri(uri, IPP_SCHEMES):
            digest = sha256(uri.encode()).hexdigest()
            options[uri] = PrinterOption(
                f"ipp:{digest}", name.strip()[:128] or urlsplit(uri).hostname, uri
            )
    return sorted(options.values(), key=lambda item: (item.name.casefold(), item.id))


async def list_printers() -> dict:
    configured = await configured_printers()
    configured_uris = {printer.uri for printer in configured}
    try:
        discovered = await network_printers()
        discovery_available = True
    except (OSError, TimeoutError, RuntimeError):
        discovered = []
        discovery_available = False
    printers = [*configured, *(item for item in discovered if item.uri not in configured_uris)]
    return {
        "selectedId": next(
            (item.id for item in configured if item.queue == selected_queue()), None
        ),
        "printers": [item.payload() for item in printers],
        "discoveryAvailable": discovery_available,
    }


def roll_default_media(attributes: dict) -> str | None:
    media = attributes.get("media-col-ready")
    if not isinstance(media, dict) or media.get("media-type") != "roll":
        return None
    size = media.get("media-size")
    if not isinstance(size, dict):
        return None
    width, length = size.get("x-dimension"), size.get("y-dimension")
    if type(width) is not int or not 1200 <= width <= 100_000 or not isinstance(length, dict):
        return None
    lower, upper = length.get("lower"), length.get("upper")
    if type(lower) is not int or type(upper) is not int or not 0 < lower <= upper <= 100_000:
        return None
    return f"Custom.{width / 100:g}x{max(lower, min(3000, upper)) / 100:g}mm"


def save_queue(queue: str, path: Path) -> None:
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(queue + "\n")
            stream.flush()
            os.fsync(stream.fileno())
            os.chmod(temporary, 0o644)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


async def select_printer(printer_id: str, path: Path = QUEUE_FILE) -> dict:
    configured = await configured_printers()
    if printer := next((item for item in configured if item.id == printer_id), None):
        assert printer.queue is not None
        save_queue(printer.queue, path)
        return {"selectedId": printer.id}

    if not re.fullmatch(r"ipp:[0-9a-f]{64}", printer_id):
        raise ValueError("Select a printer from the available list")
    printer = next((item for item in await network_printers() if item.id == printer_id), None)
    if not printer:
        raise ValueError("The selected network printer is unavailable. Scan again.")
    if existing := next((item for item in configured if item.uri == printer.uri), None):
        assert existing.queue is not None
        save_queue(existing.queue, path)
        return {"selectedId": existing.id}

    queue = "wherehouse-labels-" + printer_id[4:20]
    # Reject a name collision before CUPS can change an existing destination.
    _, assignments = await command("lpstat", "-h", CUPS_SOCKET, "-v", timeout=2)
    if queue_uri(assignments, queue):
        raise RuntimeError("This label queue already exists with a different printer")

    probe_status, response = await command(
        "ipptool", "-X", "-T", "2", printer.uri, str(READY_TEST), timeout=3
    )
    if probe_status != 0:
        raise RuntimeError("The network printer is offline or does not accept IPP jobs")
    media = roll_default_media(ipp_attributes(response))
    options = ["-o", f"media-default={media}"] if media else []
    code, _ = await command(
        "lpadmin",
        "-h",
        CUPS_SOCKET,
        "-p",
        queue,
        "-E",
        "-v",
        printer.uri,
        "-m",
        "everywhere",
        "-D",
        printer.name,
        "-o",
        "printer-is-shared=false",
        "-o",
        "printer-error-policy=abort-job",
        *options,
        timeout=5,
    )
    if code != 0:
        raise RuntimeError("CUPS could not add this driverless printer")
    save_queue(queue, path)
    return {"selectedId": f"queue:{queue}"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("list", "select"))
    parser.add_argument("printer_id", nargs="?")
    args = parser.parse_args()
    try:
        result = asyncio.run(
            list_printers() if args.action == "list" else select_printer(args.printer_id or "")
        )
    except (ValueError, RuntimeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
    except (OSError, TimeoutError):
        print(
            json.dumps({"ok": False, "error": "The printer service could not complete the request"})
        )
    else:
        print(json.dumps({"ok": True, "status": result}))


if __name__ == "__main__":
    main()
