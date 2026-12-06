"""Cut settings for the Brother QL-820NWB's IPP and raster capabilities."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class CutSettings:
    every: int = 1
    at_end: bool = True

    def __post_init__(self) -> None:
        if not 0 <= self.every <= 255:
            raise ValueError("Cut frequency must be between 0 and 255")

    @classmethod
    def from_environment(cls) -> "CutSettings":
        at_end = os.environ.get("WHEREHOUSE_LABEL_CUT_AT_END", "1")
        if at_end not in {"0", "1"}:
            raise ValueError("Cut at end must be 0 or 1")
        return cls(int(os.environ.get("WHEREHOUSE_LABEL_CUT_EVERY", "1")), at_end == "1")

    def ipp_options(self) -> tuple[str, ...]:
        if self.every > 1 or (self.every and not self.at_end):
            raise ValueError(
                "Independent cut interval and end settings require a Brother raster queue"
            )
        if self.every == 1:
            return "-o", "finishings=60", "-o", "CutMedia=EndOfPage"
        if self.at_end:
            return "-o", "finishings=63", "-o", "CutMedia=EndOfJob"
        return "-o", "finishings=3", "-o", "CutMedia=None"

    def raster_commands(self) -> bytes:
        auto = bytes((0x1B, 0x69, 0x4D, 0x40 if self.every else 0))
        interval = bytes((0x1B, 0x69, 0x41, self.every)) if self.every else b""
        end = bytes((0x1B, 0x69, 0x4B, 0x08 if self.at_end else 0))
        return auto + interval + end
