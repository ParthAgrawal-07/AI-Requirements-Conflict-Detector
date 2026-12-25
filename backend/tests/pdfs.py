"""PDF files for tests: written with ReportLab, read back with PDFium."""

import io
from collections.abc import Iterable
from dataclasses import dataclass, field

import pypdfium2 as pdfium
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

from app.ingestion.parsers.pdf_lines import PDFIUM_LOCK

FONT = "Helvetica"
WIDTH, HEIGHT = 595, 842  # A4 in points
LINE = 1.2  # line spacing, as a fraction of the font size


@dataclass
class Page:
    """Text placed at (x, baseline y) from the top left corner; ``\\n`` starts the next line."""

    items: list[tuple[float, float, str, float]] = field(default_factory=list)
    turned: int = 0  # degrees the whole page is drawn turned by, as in a landscape table

    def text(self, x: float, y: float, text: str, size: float = 11) -> "Page":
        for number, line in enumerate(text.split("\n")):
            self.items.append((x, y + number * LINE * size, line, size))
        return self

    def wrapped(self, x: float, top: float, text: str, size: float, width: float) -> float:
        """Text wrapped to ``width``; returns where it ends."""
        lines = simpleSplit(text, FONT, size, width)
        self.text(x, top + size, "\n".join(lines), size)
        return top + len(lines) * LINE * size


def pdf_bytes(pages: Iterable[Page], *, password: str | None = None) -> bytes:
    buffer = io.BytesIO()
    encryption = StandardEncryption(password, ownerPassword="owner") if password else None
    canvas = Canvas(buffer, encrypt=encryption, invariant=1)
    for page in pages:
        canvas.setPageSize((HEIGHT, WIDTH) if page.turned in (90, 270) else (WIDTH, HEIGHT))
        shift = {0: (0, 0), 90: (HEIGHT, 0), 180: (WIDTH, HEIGHT), 270: (0, WIDTH)}
        canvas.translate(*shift[page.turned])
        canvas.rotate(page.turned)
        for x, y, text, size in page.items:
            canvas.setFont(FONT, size)
            canvas.drawString(x, HEIGHT - y, text)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def pdf_text(data: bytes) -> str:
    """The text of every page, with whitespace collapsed."""
    with PDFIUM_LOCK, pdfium.PdfDocument(data) as document:
        pages = [page.get_textpage().get_text_range() for page in document]
    return " ".join(" ".join(pages).split())
