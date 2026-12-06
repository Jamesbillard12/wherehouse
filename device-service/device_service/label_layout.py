"""Compose a label in physical units for PDF, raster and the on-screen preview."""

from dataclasses import dataclass
from functools import cache
from io import BytesIO
from math import isfinite
from pathlib import Path

POINTS_PER_MM = 72 / 25.4
COMPACT_QR_SIZE = 18 * POINTS_PER_MM


@dataclass(frozen=True)
class Label:
    payload: str
    name: str = ""
    code: str = ""
    compact: bool = False


@dataclass(frozen=True)
class LabelMedia:
    width: float
    height: float
    left: float = 0
    bottom: float = 0
    right: float = 0
    top: float = 0

    def __post_init__(self) -> None:
        values = (self.width, self.height, self.left, self.bottom, self.right, self.top)
        if (
            any(not isfinite(value) or value < 0 for value in values)
            or max(self.width, self.height) > 1000 * POINTS_PER_MM
            or min(self.printable_width, self.printable_height) < 12 * POINTS_PER_MM
        ):
            raise ValueError("Media does not have a usable label area")

    @property
    def printable_width(self) -> float:
        return self.width - self.left - self.right

    @property
    def printable_height(self) -> float:
        return self.height - self.bottom - self.top


@cache
def label_fonts() -> tuple[str, str]:
    import reportlab
    from reportlab.pdfbase.pdfmetrics import registerFont
    from reportlab.pdfbase.ttfonts import TTFont

    directory = Path(reportlab.__file__).with_name("fonts")
    names = ("DejaVuSans-Bold", "DejaVuSansMono-Bold")
    if all((directory / f"{name}.ttf").is_file() for name in names):
        for name in names:
            registerFont(TTFont(name, str(directory / f"{name}.ttf")))
        return names
    return "Helvetica-Bold", "Courier-Bold"


def label_drawing(label: Label, media: LabelMedia):
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.lib.colors import white
    from reportlab.pdfbase.pdfmetrics import stringWidth

    image = Drawing(media.width, media.height)
    image.add(Rect(0, 0, media.width, media.height, strokeColor=None, fillColor=white))
    width, height = media.printable_width, media.printable_height
    size = min(width, height)
    fonts = label_fonts()
    lines = (
        []
        if label.compact
        else [(value, font) for value, font in zip((label.name, label.code), fonts) if value]
    )
    if label.compact:
        size = min(size, COMPACT_QR_SIZE)
    if not lines:
        qr_x = media.left + (width - size) / 2
        qr_y = media.bottom + (height - size) / 2
    else:
        gap = min(width, height) * 0.04
        side_size = min(height, width * 0.62)
        stack_size = min(width, height * 0.72)
        if side_size > stack_size:
            size = side_size
            qr_x = media.left
            qr_y = media.bottom + (height - size) / 2
            text_width = width - size - 2 * gap
            text_height = height
            center = media.left + size + gap + text_width / 2
        else:
            size = stack_size
            qr_x = media.left + (width - size) / 2
            qr_y = media.bottom + height - size
            text_width = width - 2 * gap
            text_height = height - size
            center = media.left + width / 2

        font_size = min(16, text_height / (1.35 * (len(lines) + 1)), text_width / 3)
        baseline = media.bottom + (text_height + (len(lines) - 1) * 1.35 * font_size) / 2
        baseline -= font_size * 0.35
        for value, font in lines:
            value = " ".join(value.split())
            if font == fonts[0] and stringWidth(value, font, font_size) > text_width:
                while value and stringWidth(value + "…", font, font_size) > text_width:
                    value = value[:-1]
                value = value.rstrip() + "…"
            available_size = min(font_size, text_width / max(stringWidth(value, font, 1), 1))
            image.add(
                String(
                    center,
                    baseline,
                    value,
                    fontName=font,
                    fontSize=available_size,
                    textAnchor="middle",
                )
            )
            baseline -= 1.35 * font_size

    image.add(
        QrCodeWidget(label.payload, x=qr_x, y=qr_y, barWidth=size, barHeight=size, barBorder=4),
    )
    return image


def render_pdf(labels: tuple[Label, ...], media: LabelMedia, destination: Path) -> None:
    from reportlab.graphics import renderPDF
    from reportlab.pdfgen.canvas import Canvas

    document = Canvas(str(destination), pagesize=(media.width, media.height))
    document.setTitle("WhereHouse QR label")
    for label in labels:
        renderPDF.draw(label_drawing(label, media), document, 0, 0)
        document.showPage()
    document.save()


def preview_png(label: Label, media: LabelMedia) -> bytes:
    from reportlab.graphics import renderPM

    # Bound the socket response even when the queue is configured for a long roll.
    dpi = min(300, 900 * 72 / max(media.width, media.height))
    image = renderPM.drawToPIL(label_drawing(label, media), dpi=dpi).convert("L")
    buffer = BytesIO()
    image.point(lambda value: 255 if value >= 128 else 0, mode="1").save(buffer, format="PNG")
    return buffer.getvalue()
