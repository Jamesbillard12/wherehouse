"""Serve one discovery request on a systemd-accepted Unix socket."""

import asyncio
import json
import logging
import socket
from contextlib import suppress
from typing import Literal, TypedDict

from .cups import CupsDiscoveryProvider
from .discovery import (
    ClientDisconnected,
    DevicePayload,
    DiscoveryUnavailable,
    device_payload,
    until_disconnect,
)

logger = logging.getLogger(__name__)


class DiscoveryResult(TypedDict):
    status: Literal["ok"]
    devices: list[DevicePayload]


class DiscoveryError(TypedDict):
    status: Literal["timeout", "unavailable"]


async def discovery_payload(provider: CupsDiscoveryProvider) -> DiscoveryResult | DiscoveryError:
    try:
        devices = await provider.discover()
    except TimeoutError:
        logger.warning("CUPS printer discovery timed out")
        return {"status": "timeout"}
    except DiscoveryUnavailable:
        logger.warning("CUPS printer discovery is unavailable")
        return {"status": "unavailable"}
    return {
        "status": "ok",
        "devices": [device_payload(device) for device in sorted(devices, key=lambda d: d.name)],
    }


async def serve(connection: socket.socket) -> None:
    reader, writer = await asyncio.open_unix_connection(sock=connection)
    try:
        # No request body or arguments are accepted. Any input or EOF ends the scan.
        payload = await until_disconnect(
            discovery_payload(CupsDiscoveryProvider(server="/run/cups/cups.sock")), reader.read(1)
        )
        writer.write(json.dumps(payload).encode() + b"\n")
        await writer.drain()
    except (ClientDisconnected, ConnectionError):
        pass
    finally:
        writer.close()
        with suppress(ConnectionError):
            await writer.wait_closed()


if __name__ == "__main__":
    with socket.socket(fileno=0) as connection:
        asyncio.run(serve(connection))
