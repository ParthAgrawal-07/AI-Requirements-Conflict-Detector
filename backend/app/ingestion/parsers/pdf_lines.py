"""
Text lines of a PDF page, read with PDF Oxide (US-02, FR-03). Owner: Bansil.

PDF Oxide reports single characters: the letter, its place on the baseline, its width and its
font size. This module puts them together as ``Line`` objects for ``pdf_layout``:

- Characters that follow each other on one baseline form a line. A gap wider than a word space,
  or a jump back, starts a new line: that is how the cells of a borderless table stay apart.
- A gap inside a line that no space character fills becomes a space.
- A page whose text runs sideways (a landscape table) is turned until most of it is level.
- Lines of the same size that follow each other at normal line spacing share a block (a paragraph).
"""

import math
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from statistics import median

from pdf_oxide import PdfDocument, TextChar, quiet_logs

from app.ingestion.parsers.pdf_layout import Line, Word

# Its warnings about a damaged file quote the file, which belongs in no log.
quiet_logs()

# "ﬁ" and the like: one glyph and one character code for two or three letters.
_LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}

# All fractions of the font size.
_WORD_GAP = 0.09  # a gap this much wider than the line's usual one is a missing space
_LINE_GAP = 0.8  # a gap this wide ends the line: the next text is another cell
_BACK_JUMP = 0.5  # overlap by kerning is smaller than this; more is a new line
_BASELINE_SHIFT = 0.5  # superscripts stay on their line
_BLOCK_STEP = 1.5  # most the next baseline of the same paragraph may be below this one
_SAME_SIZE = 0.1  # text that differs more than this in size is another paragraph
_ASCENT, _DESCENT = 0.8, 0.2  # line extent for a font that does not give its own

_Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class _Char:
    """One character. ``start``/``end`` run along the baseline, ``across`` is its offset."""

    text: str
    box: _Box  # x0, y0, x1, y1 from the page's top left
    start: float
    end: float
    across: float
    angle: int
    size: float


def page_lines(document: PdfDocument, number: int) -> tuple[list[Line], float]:
    """Non-empty text lines of a page, with word positions (for splitting fused cells), and
    the page's height, both as seen when most of the text is level."""
    media, crop = document.page_media_box(number), document.page_crop_box(number)
    left, bottom, right, top = _overlap(media, crop) if crop else media
    # In drawing order: the reader's own order mixes the columns and cells of a page.
    drawn = document.extract_chars(number, reading_order="content_stream")
    chars = list(_chars(drawn, _Turn(0, left, bottom, right, top)))
    angles = Counter(c.angle for c in chars if c.text.strip())
    angle = angles.most_common(1)[0][0] if angles else 0
    if angle in (90, 180, 270):
        chars = list(_chars(drawn, _Turn(360 - angle, left, bottom, right, top)))
    return _lines(chars), right - left if angle in (90, 270) else top - bottom


def _overlap(media: _Box, crop: _Box) -> _Box:
    """The part of the page that shows: a crop box may reach past the page, or miss it."""
    left, bottom = max(media[0], crop[0]), max(media[1], crop[1])
    right, top = min(media[2], crop[2]), min(media[3], crop[3])
    return (left, bottom, right, top) if left < right and bottom < top else media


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


def _chars(drawn: Iterable[TextChar], turn: _Turn) -> Iterator[_Char]:
    """The page's visible characters in drawing order."""
    for char in drawn:
        text = _clean(char.char)
        x, y = char.origin_x, char.origin_y
        if not text or not turn.shows(x, y):
            continue  # nothing to read, or cut off by the page's edge
        a, b = char.matrix[:2] if char.matrix else (1.0, 0.0)
        along = math.hypot(a, b) or 1.0
        size = char.font_size
        # The box is the character's width by its font size, turned with the text.
        level, upright = abs(a / along), abs(b / along)
        width = (
            (char.bbox[2] - size * upright) / level
            if level > upright
            else (char.bbox[3] - size * level) / upright
        )
        x0, y0 = turn(x, y)
        x1, y1 = turn(x + a / along * width, y + b / along * width)
        ahead_x, ahead_y = turn(x + a / along, y + b / along)
        angle = round(math.degrees(math.atan2(ahead_y - y0, ahead_x - x0))) % 360
        cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        ascent, descent = (size * part for part in _extent(char))
        xs = [end + sin * up for end in (x0, x1) for up in (ascent, -descent)]
        ys = [end - cos * up for end in (y0, y1) for up in (ascent, -descent)]
        yield _Char(
            text,
            (min(xs), min(ys), max(xs), max(ys)),
            start=x0 * cos + y0 * sin,
            end=x1 * cos + y1 * sin,
            across=y0 * cos - x0 * sin,
            angle=angle,
            size=size,
        )


def _extent(char: TextChar) -> tuple[float, float]:
    """How far the character's font reaches above and below the baseline, as fractions of its
    size. The same for every character of a font, so a line has one height."""
    ascent, descent = char.font_ascent or 0.0, abs(char.font_descent or 0.0)
    if ascent <= 0 or descent <= 0 or ascent + descent > 2:
        return _ASCENT, _DESCENT
    # A line is at least as tall as its font size.
    stretch = max(1.0, 1 / (ascent + descent))
    return ascent * stretch, descent * stretch


def _clean(char: str) -> str:
    """The character as text; nothing for control characters and zero-width marks."""
    if char and char in "\t\r\n":
        return " "
    # U+200B and U+FEFF are zero-width marks that some writers put at every line break.
    if char < " " or char in "\x7f\u200b\ufeff\ufffe\uffff":
        return ""
    return _LIGATURES.get(char, char)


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
    missing = {id(b) for _, b, gap in pairs if gap > usual + _WORD_GAP}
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
