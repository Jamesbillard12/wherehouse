from typing import Literal

from pydantic import BaseModel


class DiscoveredPrinter(BaseModel):
    id: str
    name: str
    connectionType: Literal["Usb", "Network"]
    manufacturer: str | None
    model: str | None


class PrinterDiscoveryRead(BaseModel):
    devices: list[DiscoveredPrinter]
