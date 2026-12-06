import asyncio
import logging
from collections.abc import Coroutine, Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import Protocol, TypedDict

logger = logging.getLogger("uvicorn.error.wherehouse.discovery")


class ConnectionType(IntEnum):
    Usb = 0
    Network = 1


@dataclass(frozen=True)
class DiscoveredDevice:
    id: str
    name: str
    connection_type: ConnectionType
    manufacturer: str | None
    model: str | None


class DiscoveryProvider(Protocol):
    async def discover(self) -> Sequence[DiscoveredDevice]: ...


class DiscoveryUnavailable(Exception):
    pass


class ClientDisconnected(Exception):
    pass


async def until_disconnect[T, D](
    operation: Coroutine[None, None, T], disconnected: Coroutine[None, None, D]
) -> T:
    discovery = asyncio.create_task(operation)
    disconnect = asyncio.create_task(disconnected)
    try:
        done, _ = await asyncio.wait((discovery, disconnect), return_when=asyncio.FIRST_COMPLETED)
        if discovery in done:
            return discovery.result()
        disconnect.result()
        raise ClientDisconnected
    finally:
        discovery.cancel()
        disconnect.cancel()
        await asyncio.gather(discovery, disconnect, return_exceptions=True)


class DevicePayload(TypedDict):
    id: str
    name: str
    connectionType: str
    manufacturer: str | None
    model: str | None


def device_payload(device: DiscoveredDevice) -> DevicePayload:
    return {
        "id": device.id,
        "name": device.name,
        "connectionType": device.connection_type.name,
        "manufacturer": device.manufacturer,
        "model": device.model,
    }


class FakeDiscoveryProvider:
    async def discover(self) -> Sequence[DiscoveredDevice]:
        logger.info("Starting fake device discovery")
        try:
            await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            logger.warning("Fake device discovery was cancelled")
            raise

        devices = (
            DiscoveredDevice(
                "usb-brother-1", "Garage Printer", ConnectionType.Usb, "Brother", "QL-800"
            ),
            DiscoveredDevice(
                "network-brother-1", "Attic Printer", ConnectionType.Network, "Brother", "QL-820NWB"
            ),
        )
        logger.info("Fake device discovery found %d devices", len(devices))
        return devices
