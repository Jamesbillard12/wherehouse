"""Encode monochrome Brother QL pages for a raw, 300 dpi raster transport."""

from collections.abc import Sequence
from dataclasses import dataclass

from .brother_cutting import CutSettings

ROW_BYTES = 90
HEAD_DOTS = ROW_BYTES * 8


@dataclass(frozen=True)
class RasterStock:
    width_mm: int
    die_cut_length_mm: int
    printable_width: int
    right_margin: int
    rows: int
    feed_margin: int

    @property
    def media_type(self) -> int:
        return 0x0B if self.die_cut_length_mm else 0x0A


def raster_stock(name: str) -> RasterStock:
    continuous = {"29": (306, 6), "38": (413, 12), "50": (554, 12), "54": (590, 0), "62": (696, 12)}
    die_cut = {
        "29x42-die-cut": RasterStock(29, 42, 306, 6, 425, 0),
        "29x90-die-cut": RasterStock(29, 90, 306, 6, 991, 0),
        "38x90-die-cut": RasterStock(38, 90, 413, 12, 991, 0),
        "62x29-die-cut": RasterStock(62, 29, 696, 12, 271, 0),
        "62x100-die-cut": RasterStock(62, 100, 696, 12, 1109, 0),
    }
    if name in die_cut:
        return die_cut[name]
    width, separator, length = name.removesuffix("-roll").partition("x")
    if (
        not name.endswith("-roll")
        or not separator
        or width not in continuous
        or not length.isdecimal()
    ):
        raise ValueError("Unsupported Brother raster stock")
    dots = round(int(length) * 300 / 25.4) - 70
    if not 260 <= dots <= 11741:
        raise ValueError("Continuous stock length cannot fit the QR code or exceeds 1000 mm")
    printable_width, right_margin = continuous[width]
    return RasterStock(int(width), 0, printable_width, right_margin, dots, 35)


def encode_raster_job(pages: Sequence[bytes], stock: RasterStock, cutting: CutSettings) -> bytes:
    if not pages or any(len(page) != stock.rows * ROW_BYTES for page in pages):
        raise ValueError("Raster pages must match the configured Brother printhead and stock")
    result = bytearray(bytes(400) + b"\x1b@")
    for index, page in enumerate(pages):
        result.extend(b"\x1bi\x61\x01")
        result.extend(b"\x1bi\x21\x01")
        result.extend(
            b"\x1biz" + bytes((0x8E, stock.media_type, stock.width_mm, stock.die_cut_length_mm))
        )
        result.extend(stock.rows.to_bytes(4, "little") + bytes((int(index > 0), 0)))
        result.extend(cutting.raster_commands())
        result.extend(b"\x1bid" + stock.feed_margin.to_bytes(2, "little") + b"M\x00")
        for offset in range(0, len(page), ROW_BYTES):
            result.extend(b"g\x00\x5a" + page[offset : offset + ROW_BYTES])
        result.append(0x1A if index == len(pages) - 1 else 0x0C)
    return bytes(result)
