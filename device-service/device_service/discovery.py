import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import Protocol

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
