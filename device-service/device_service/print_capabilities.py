"""Read configured CUPS media and advertised IPP finishing capabilities."""

import plistlib
import re
from dataclasses import dataclass, field
from xml.parsers.expat import ExpatError

from .brother_cutting import CutSettings
from .label_layout import POINTS_PER_MM, LabelMedia

BROTHER_RASTER_MODEL = re.compile(r"Brother.*\bQL-820NWBC?\b", re.IGNORECASE)
MARGIN_FIELDS = ("left", "bottom", "right", "top")
CUT_CHOICES = {3: "None", 11: "Auto", 60: "EndOfPage", 63: "EndOfJob"}


def ipp_attributes(output: str) -> dict:
    try:
        return {
            key: value
            for group in plistlib.loads(output.encode())["Tests"][0]["ResponseAttributes"]
            for key, value in group.items()
        }
    except (
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        AttributeError,
        plistlib.InvalidFileException,
        ExpatError,
    ):
        return {}


def media_from_ipp(attributes: dict, dimensions: tuple[float, float] | None) -> LabelMedia | None:
    # A CUPS default describes the job's page. A ready roll contributes margins
    # only when its width and length (or length range) match that page.
    fields = ("media-col-ready", "media-col-default")
    for field_name in fields if dimensions else reversed(fields):
        collections = attributes.get(field_name, [])
        for collection in collections if isinstance(collections, list) else [collections]:
            try:
                scale = POINTS_PER_MM / 100
                size = collection["media-size"]
                values = (size["x-dimension"], size["y-dimension"])
                if dimensions is None:
                    if any(not isinstance(value, int) for value in values):
                        continue
                    width, height = (value * scale for value in values)
                else:
                    width, height = dimensions
                    if not all(
                        abs(value - selected / scale) <= 1
                        if isinstance(value, int)
                        else value["lower"] - 1 <= selected / scale <= value["upper"] + 1
                        for value, selected in zip(values, dimensions)
                    ):
                        continue
                margins = tuple(
                    collection[f"media-{side}-margin"] * scale for side in MARGIN_FIELDS
                )
                return LabelMedia(width, height, *margins)
            except (KeyError, TypeError, ValueError):
                continue
    return None


def media_from_queue(ppd: str, attributes: dict) -> LabelMedia | None:
    default = re.search(r"^\*DefaultPageSize:\s+(\S+)", ppd, re.MULTILINE)
    if default is None:
        return media_from_ipp(attributes, None)
    page = default[1]
    custom = re.fullmatch(r"Custom\.([\d.]+)x([\d.]+)(mm|cm|in|pt)?", page)
    try:
        if custom:
            factor = {"mm": POINTS_PER_MM, "cm": 10 * POINTS_PER_MM, "in": 72, "pt": 1}
            width, height = (
                float(value) * factor[custom[3] or "pt"] for value in custom.group(1, 2)
            )
            if media := media_from_ipp(attributes, (width, height)):
                return media
            margins = re.search(r'^\*HWMargins:\s+"([^"]+)"', ppd, re.MULTILINE)
            return LabelMedia(width, height, *map(float, margins[1].split())) if margins else None
        size = re.search(
            rf'^\*PaperDimension {re.escape(page)}(?:/[^:]*)?:\s+"([^"]+)"', ppd, re.MULTILINE
        )
        area = re.search(
            rf'^\*ImageableArea {re.escape(page)}(?:/[^:]*)?:\s+"([^"]+)"', ppd, re.MULTILINE
        )
        if size:
            width, height = map(float, size[1].split())
            if area:
                left, bottom, right, top = map(float, area[1].split())
                return LabelMedia(width, height, left, bottom, width - right, height - top)
            return media_from_ipp(attributes, (width, height))
    except (TypeError, ValueError):
        pass
    return None


@dataclass(frozen=True)
class PrinterCapabilities:
    media: LabelMedia | None
    finishings: frozenset[int] = frozenset()
    cups_cut_options: dict[int, str] = field(default_factory=dict)
    brother_raster: bool = False

    def cut_options(self, settings: CutSettings) -> tuple[str, ...]:
        if not (self.finishings.intersection({11, 60, 63}) or self.cups_cut_options):
            return ()
        if settings.every > 1 or (settings.every and not settings.at_end):
            raise ValueError("This cut interval requires a compatible raster printer")
        requested = 60 if settings.every else 63 if settings.at_end else 3
        # If per-page trim is unsupported, a supported end trim can still cut a job.
        choices = (60, 63, 11) if requested == 60 else (requested,)
        for value in choices:
            options = ("-o", f"finishings={value}") if value in self.finishings else ()
            if choice := self.cups_cut_options.get(value):
                options += ("-o", f"CutMedia={choice}")
            if options:
                return options
        return ()


def printer_capabilities(ppd: str, attributes: dict) -> PrinterCapabilities:
    finishings = attributes.get("finishings-supported", [])
    if isinstance(finishings, int):
        finishings = [finishings]
    if not isinstance(finishings, list):
        finishings = []
    options = {
        int(match[1]): match[2]
        for match in re.finditer(
            r'^\*cupsIPPFinishings (\d+)/[^:]+:\s+"\*CutMedia (\w+)"', ppd, re.MULTILINE
        )
        if int(match[1]) in CUT_CHOICES
    }
    for value, choice in CUT_CHOICES.items():
        if re.search(rf"^\*CutMedia {choice}(?:/[^:]*)?:", ppd, re.MULTILINE):
            options.setdefault(value, choice)
    model = attributes.get("printer-make-and-model")
    return PrinterCapabilities(
        media_from_queue(ppd, attributes),
        frozenset(value for value in finishings if type(value) is int),
        options,
        isinstance(model, str) and bool(BROTHER_RASTER_MODEL.search(model)),
    )
