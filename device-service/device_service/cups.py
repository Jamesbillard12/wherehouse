import asyncio
import os
import re
from collections.abc import Iterator
from hashlib import sha256
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import UUID

from .discovery import ConnectionType, DiscoveredDevice, DiscoveryUnavailable

NETWORK_SCHEMES = {"dnssd", "ipp", "ipps", "lpd", "socket"}
BROTHER_MODELS = re.compile(r"\bQL-(?:800|820NWBC?)\b", re.IGNORECASE)


def device_records(output: str) -> Iterator[dict[str, str]]:
    record = {}
    for line in output.splitlines():
        if line.startswith("Device: uri = "):
            if record:
                yield record
            record = {"uri": line.removeprefix("Device: uri = ").strip()}
        elif record and line.startswith("        "):
            key, separator, value = line.strip().partition(" = ")
            if separator:
                record[key] = value.strip()
    if record:
        yield record


def parse_devices(output: str) -> list[DiscoveredDevice]:
    devices = {}
    # Pick the same representative regardless of the order in which backends respond.
    for record in sorted(device_records(output), key=lambda record: tuple(sorted(record.items()))):
        try:
            uri = urlsplit(record["uri"])
            hostname = uri.hostname
            port = uri.port
        except ValueError:
            continue
        if not hostname or uri.username is not None:
            continue

        query = parse_qs(uri.query)
        if uri.scheme == "usb" and record.get("class") == "direct":
            connection = ConnectionType.Usb
            serial = next(iter(query.get("serial", [])), None)
            identity = (hostname, unquote(uri.path).casefold(), serial)
        elif uri.scheme in NETWORK_SCHEMES and record.get("class") == "network":
            connection = ConnectionType.Network
            identity = (uri.scheme, hostname.rstrip("."), port, uri.path, uri.query)
            if uri.scheme == "dnssd":
                # IPP and IPPS announcements can describe the same DNS-SD service instance.
                service = unquote(hostname).casefold().rstrip(".")
                service = service.replace("._ipps._tcp.", "._ipp._tcp.")
                identity = ("dnssd", service)
            if uuid_values := query.get("uuid"):
                try:
                    identity = ("uuid", UUID(uuid_values[0]))
                except ValueError:
                    pass
        else:
            continue

        name = record.get("info") or record.get("make-and-model")
        make_and_model = record.get("make-and-model", "")
        device_id = record.get("device-id", "")
        metadata = " ".join((name or "", make_and_model, device_id, unquote(record["uri"])))
        fields = dict(field.split(":", 1) for field in device_id.split(";") if ":" in field)
        manufacturer = fields.get("MFG") or fields.get("MANUFACTURER")
        model = fields.get("MDL") or fields.get("MODEL")
        if "brother" in metadata.casefold():
            manufacturer = "Brother"
            if match := BROTHER_MODELS.search(metadata):
                model = match.group().upper()
        if not name or name.casefold() == "unknown":
            name = make_and_model if make_and_model.casefold() != "unknown" else None
        name = name or " ".join(filter(None, (manufacturer, model))) or "CUPS printer"
        fingerprint = sha256(repr((connection.name, identity)).encode()).hexdigest()
        identifier = f"cups-{fingerprint}"
        devices.setdefault(
            identifier, DiscoveredDevice(identifier, name, connection, manufacturer, model)
        )
    return list(devices.values())


class CupsDiscoveryProvider:
    def __init__(self, *, server: str | None = None, timeout: float = 12):
        self.server = server
        self.timeout = timeout

    async def discover(self) -> list[DiscoveredDevice]:
        command = [
            "lpinfo",
            "--include-schemes",
            ",".join(("usb", *sorted(NETWORK_SCHEMES))),
            "--timeout",
            "5",
            "-l",
            "-v",
        ]
        if self.server:
            command[1:1] = ["-h", self.server]
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                env={**os.environ, "LC_ALL": "C"},
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as exc:
            raise DiscoveryUnavailable from exc

        try:
            async with asyncio.timeout(self.timeout):
                stdout, _ = await process.communicate()
        finally:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                # Drain pipes as well as reaping the process after cancellation or timeout.
                await process.communicate()
        if process.returncode != 0:
            raise DiscoveryUnavailable
        return parse_devices(stdout.decode(errors="replace"))
