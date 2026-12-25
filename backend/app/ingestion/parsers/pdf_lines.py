"""
Text lines of a PDF page, read with PDFium (US-02, FR-03). Owner: Bansil.

PDFium reports single characters: the letter, its box, its place on the baseline and its font
size. This module puts them together as ``Line`` objects for ``pdf_layout``:

- Characters that follow each other on one baseline form a line. A gap wider than a word space,
  or a jump back, starts a new line: that is how the cells of a borderless table stay apart.
- A gap inside a line that no space character fills becomes a space.
- A page whose text runs sideways (a landscape table) is turned until most of it is level.
- Lines of the same size that follow each other at normal line spacing share a block (a paragraph).

PDFium is not thread-safe, so every call into it goes through ``PDFIUM_LOCK``.
"""

import ctypes
import math
import threading
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from statistics import median
from typing import Any

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from app.ingestion.parsers.pdf_layout import Line, Word

PDFIUM_LOCK = threading.Lock()

# All fractions of the font size.
_WORD_GAP = 0.09  # a gap this much wider than the line's usual one is a missing space
_LINE_GAP = 0.8  # a gap this wide ends the line: the next text is another cell
_BACK_JUMP = 0.5  # overlap by kerning is smaller than this; more is a new line
_BASELINE_SHIFT = 0.5  # superscripts stay on their line
_BLOCK_STEP = 1.5  # most the next baseline of the same paragraph may be below this one
_SAME_SIZE = 0.1  # text that differs more than this in size is another paragraph
_ASCENT, _DESCENT = 0.8, 0.2  # line extent for a font that does not give its own

_LINE_END_HYPHEN = "\x02"  # what PDFium reports for a hyphen that breaks a word over two lines


@dataclass(frozen=True)
class _Char:
    """One character. ``start``/``end`` run along the baseline, ``across`` is its offset."""

    text: str
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 from the page's top left
    start: float
    end: float
    across: float
    angle: int
    size: float
    space_before: bool  # PDFium saw a word space before it that has no box of its own


def page_lines(page: pdfium.PdfPage) -> tuple[list[Line], float]:
    """Non-empty text lines of a page, with word positions (for splitting fused cells), and
    the page's height, both as seen when most of the text is level."""
    left, bottom, right, top = page.get_cropbox()
    text_page = page.get_textpage()
    try:
        chars = list(_chars(text_page, _Turn(0, left, bottom, right, top)))
        angles = Counter(c.angle for c in chars if c.text.strip())
        angle = angles.most_common(1)[0][0] if angles else 0
        if angle in (90, 180, 270):
            chars = list(_chars(text_page, _Turn(360 - angle, left, bottom, right, top)))
    finally:
        text_page.close()
    return _lines(chars), right - left if angle in (90, 270) else top - bottom


def _lines(page_chars: Iterable[_Char]) -> list[Line]:
    lines: list[Line] = []
    block = 0
    previous: list[_Char] | None = None
    for chars in _split_lines(page_chars):
        visible = [c for c in chars if c.text.strip()]
        if not visible:
            continue
        if previous is not None and not _continues_block(previous, visible):
            block += 1
        previous = visible
        lines.append(
            Line(
                min(c.box[0] for c in visible),
                min(c.box[1] for c in visible),
                max(c.box[2] for c in visible),
                max(c.box[3] for c in visible),
                round(max(c.size for c in visible), 1),
                block,
                _words(chars),
            )
        )
    return lines


@dataclass(frozen=True)
class _Turn:
    """From PDF coordinates to points from the top left corner of the page, turned clockwise."""

    degrees: int
    left: float
    bottom: float
    right: float
    top: float

    def __call__(self, x: float, y: float) -> tuple[float, float]:
        if self.degrees == 90:
            return y - self.bottom, x - self.left
        if self.degrees == 180:
            return self.right - x, y - self.bottom
        if self.degrees == 270:
            return self.top - y, self.right - x
        return x - self.left, self.top - y

    def shows(self, x: float, y: float) -> bool:
        return self.left <= x <= self.right and self.bottom <= y <= self.top


def _chars(text_page: pdfium.PdfTextPage, turn: _Turn) -> Iterator[_Char]:
    """The page's visible characters in drawing order, without the line breaks PDFium adds."""
    fonts = _FontExtents()
    box, matrix = pdfium_c.FS_RECTF(), pdfium_c.FS_MATRIX()
    x, y = ctypes.c_double(), ctypes.c_double()
    previous: _Char | None = None
    previous_origin: tuple[float, float] | None = None
    space_before = False
    for i, text in _characters(text_page):
        if pdfium_c.FPDFText_IsGenerated(text_page, i) == 1:
            space_before = space_before or not text.strip()
            continue
        pdfium_c.FPDFText_GetCharOrigin(text_page, i, x, y)
        if not turn.shows(x.value, y.value):
            continue  # cut off by the page's edge
        origin = turn(x.value, y.value)
        if previous is not None and origin == previous_origin:
            # A ligature ("fi") comes as its letters, all with the box of the one glyph.
            previous = replace(previous, text=text, start=previous.end, space_before=False)
            yield previous
            continue
        pdfium_c.FPDFText_GetLooseCharBox(text_page, i, box)
        pdfium_c.FPDFText_GetMatrix(text_page, i, matrix)
        scale = math.sqrt(abs(matrix.a * matrix.d - matrix.b * matrix.c))
        size = pdfium_c.FPDFText_GetFontSize(text_page, i) * scale

        ax, ay = turn(box.left, box.top)
        bx, by = turn(box.right, box.bottom)
        x0, x1 = min(ax, bx), max(ax, bx)
        y0, y1 = min(ay, by), max(ay, by)
        tx, ty = turn(x.value + matrix.a, y.value + matrix.b)
        angle = round(math.degrees(math.atan2(ty - origin[1], tx - origin[0]))) % 360
        if angle == 0:
            # The box covers the glyph in some fonts and the whole line in others; the font's
            # own ascent and descent give every character of a line the same extent.
            ascent, descent = fonts.of(text_page, i)
            y0, y1 = origin[1] - ascent * size, origin[1] + descent * size
            start, end, across = x0, x1, origin[1]
        else:
            cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            start = origin[0] * cos + origin[1] * sin
            end = start + (x1 - x0) * abs(cos) + (y1 - y0) * abs(sin)
            across = origin[1] * cos - origin[0] * sin
        previous = _Char(text, (x0, y0, x1, y1), start, end, across, angle, size, space_before)
        previous_origin = origin
        space_before = False
        yield previous


def _characters(text_page: pdfium.PdfTextPage) -> Iterator[tuple[int, str]]:
    """Index and text of every character that has text."""
    high_surrogate = 0
    for i in range(text_page.count_chars()):
        code = pdfium_c.FPDFText_GetUnicode(text_page, i)
        if 0xD800 <= code < 0xDC00:
            high_surrogate = code
            continue
        if 0xDC00 <= code < 0xE000:
            if not high_surrogate:
                continue
            code = 0x10000 + ((high_surrogate - 0xD800) << 10) + (code - 0xDC00)
        high_surrogate = 0
        text = _clean(chr(code))
        if text:
            yield i, text


class _FontExtents:
    """How far each font reaches above and below the baseline, as fractions of its size."""

    def __init__(self) -> None:
        self._known: dict[int, tuple[float, float]] = {}

    def of(self, text_page: pdfium.PdfTextPage, i: int) -> tuple[float, float]:
        text_object = pdfium_c.FPDFText_GetTextObject(text_page, i)
        font = pdfium_c.FPDFTextObj_GetFont(text_object) if text_object else None
        if not font:
            return _ASCENT, _DESCENT
        key = ctypes.cast(font, ctypes.c_void_p).value or 0
        if key not in self._known:
            self._known[key] = self._read(font)
        return self._known[key]

    @staticmethod
    def _read(font: Any) -> tuple[float, float]:
        up, down = ctypes.c_float(), ctypes.c_float()
        pdfium_c.FPDFFont_GetAscent(font, 1, up)
        pdfium_c.FPDFFont_GetDescent(font, 1, down)
        ascent, descent = up.value, abs(down.value)
        if ascent <= 0 or descent <= 0 or ascent + descent > 2:
            return _ASCENT, _DESCENT
        # A line is at least as tall as its font size.
        stretch = max(1.0, 1 / (ascent + descent))
        return ascent * stretch, descent * stretch


def _clean(char: str) -> str:
    """The character as text; nothing for control characters, zero-width marks and unmapped glyphs."""
    if char == _LINE_END_HYPHEN:
        return "-"
    if char in "\t\r\n":
        return " "
    # U+200B and U+FEFF are zero-width marks that some writers put at every line break.
    return char if char >= " " and char not in "\x7f\u200b\ufeff\ufffe\uffff" else ""


def _split_lines(chars: Iterable[_Char]) -> Iterator[list[_Char]]:
    line: list[_Char] = []
    for char in chars:
        if line and not _same_line(line[-1], char):
            yield _with_spaces(line)
            line = []
        line.append(char)
    if line:
        yield _with_spaces(line)


def _with_spaces(line: list[_Char]) -> list[_Char]:
    """The line with a space in every gap between words that has none."""
    pairs = [
        (a, b, (b.start - a.end) / b.size if b.size else 0.0)
        for a, b in zip(line, line[1:], strict=False)
        if a.text.strip() and b.text.strip()
    ]
    # Letters set wide apart ("S C O P E") have a gap everywhere, so compare with the usual one.
    usual = max(0.0, median(gap for _, _, gap in pairs)) if pairs else 0.0
    missing = {id(b) for _, b, gap in pairs if b.space_before or gap > usual + _WORD_GAP}
    spaced = line[:1]
    for last, char in zip(line, line[1:], strict=False):
        if id(char) in missing:
            gap_box = (last.box[2], last.box[1], char.box[0], last.box[3])
            spaced.append(replace(last, text=" ", box=gap_box, start=last.end, end=char.start))
        spaced.append(char)
    return spaced


def _same_line(last: _Char, char: _Char) -> bool:
    size = max(last.size, char.size)
    return (
        last.angle == char.angle
        and abs(char.across - last.across) <= _BASELINE_SHIFT * size
        and -_BACK_JUMP * size <= char.start - last.end <= _LINE_GAP * size
    )


def _continues_block(last: list[_Char], line: list[_Char]) -> bool:
    """Whether ``line`` is the next line of the paragraph (or cell) that ``last`` belongs to."""
    a, b = last[0], line[0]
    if a.angle != b.angle:
        return False
    step = b.across - a.across
    if abs(step) <= _BASELINE_SHIFT * a.size:
        return True  # the rest of the same line, after a gap
    return abs(a.size - b.size) <= _SAME_SIZE * a.size and 0 < step <= _BLOCK_STEP * max(
        a.size, b.size
    )


def _words(chars: list[_Char]) -> tuple[Word, ...]:
    words: list[Word] = []
    text, start, end = "", 0.0, 0.0
    for char in chars:
        if char.text.strip() and text and not text[-1].strip():  # a word starts after a space
            words.append(Word(start, end, text))
            text = ""
        if not text:
            start = char.box[0]
        if char.text.strip():
            end = char.box[2]
        text += char.text
    if text.strip():
        words.append(Word(start, end, text))
    return tuple(words)
