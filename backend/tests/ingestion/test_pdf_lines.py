"""Lines, words and blocks put together from single characters (US-02, FR-03)."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from pdf_oxide import PdfDocument, PdfParseError, TextChar

from app.ingestion.errors import DocumentParseError
from app.ingestion.parsers import pdf_lines
from app.ingestion.parsers.pdf_layout import Line
from app.ingestion.parsers.pdf_lines import page_lines
from app.ingestion.parsers.pdf_parser import PDFParser
from tests.pdfs import HEIGHT, Page, pdf_bytes

pytestmark = pytest.mark.unit


def _lines(page: Page) -> list[Line]:
    with PdfDocument.from_bytes(pdf_bytes([page])) as document:
        return page_lines(document, 0)[0]


def _char(text: str, start: float, **extra: object) -> pdf_lines._Char:
    values: dict[str, object] = {
        "text": text,
        "box": (start, 0.0, start + 5, 10.0),
        "start": start,
        "end": start + 5,
        "across": 8.0,
        "angle": 0,
        "size": 10.0,
    }
    values.update(extra)
    return pdf_lines._Char(**values)  # type: ignore[arg-type]


def _texts(chars: list[pdf_lines._Char]) -> list[str]:
    return ["".join(c.text for c in line) for line in pdf_lines._split_lines(chars)]


def test_a_line_has_its_place_size_and_words() -> None:
    (line,) = _lines(Page().text(60, 200, "Members may borrow", 12))

    assert line.text == "Members may borrow"
    assert [w.text for w in line.words] == ["Members ", "may ", "borrow"]
    assert line.size == 12
    assert line.x0 == pytest.approx(60, abs=1)
    assert line.y0 < 200 - 8 and line.y1 > 200  # from the ascenders to the descenders
    assert line.y1 - line.y0 >= 12


def test_text_after_a_wide_gap_is_a_line_of_its_own() -> None:
    lines = _lines(Page().text(60, 200, "Input").text(160, 200, "Credentials"))

    assert [ln.text for ln in lines] == ["Input", "Credentials"]
    assert lines[0].block == lines[1].block


def test_a_gap_without_a_space_character_becomes_a_space() -> None:
    word = [_char(c, 5 * i) for i, c in enumerate("every")]
    assert _texts([*word, _char("A", 26.1)]) == ["every A"]  # pulled close by kerning
    spread = [_char(c, 7 * i) for i, c in enumerate("SCOPE")]
    assert _texts([*spread, _char("X", 37)]) == ["SCOPE X"]  # letters set wide apart
    assert _texts([_char("a", 0), _char(" ", 5), _char("b", 13)]) == ["a b"]


def test_a_jump_back_another_baseline_or_direction_starts_a_line() -> None:
    assert _texts([_char("a", 50), _char("b", 0)]) == ["a", "b"]
    assert _texts([_char("a", 0), _char("b", 5, across=20.0)]) == ["a", "b"]
    assert _texts([_char("a", 0), _char("b", 5, angle=90)]) == ["a", "b"]
    assert _texts([_char("a", 0), _char("2", 5, across=4.0, size=6.0)]) == ["a2"]  # superscript


def test_blocks_end_at_a_wide_step_or_another_size() -> None:
    page = (
        Page()
        .text(60, 100, "Scope", 14)
        .text(60, 116, "This document covers sign-in\nand sign-out.")
        .text(60, 160, "Another paragraph.")
    )
    blocks = [ln.block for ln in _lines(page)]

    assert blocks == [0, 1, 1, 2]


@pytest.mark.parametrize(
    ("raw", "text"),
    [("ﬁ", "fi"), ("\t", " "), ("", ""), ("\u200b", ""), ("\ufeff", ""), ("\x07", ""), ("é", "é")],
)
def test_characters_are_cleaned(raw: str, text: str) -> None:
    assert pdf_lines._clean(raw) == text


@pytest.mark.parametrize("turned", [0, 90, 180, 270])
def test_a_page_with_sideways_text_is_read_the_way_the_text_runs(turned: int) -> None:
    page = Page(turned=turned).text(60, 200, "REQ-001").text(160, 200, "Log in")
    page.text(60, 300, "REQ-002").text(160, 300, "Log out")
    with PdfDocument.from_bytes(pdf_bytes([page])) as document:
        lines, height = page_lines(document, 0)

    assert height == pytest.approx(HEIGHT, abs=0.5)
    assert [
        (ln.text, round(ln.x0), round(ln.y0))
        for ln in sorted(lines, key=lambda n: (round(n.y0), n.x0))
    ] == [(ln.text, round(ln.x0), round(ln.y0)) for ln in _lines(replace(page, turned=0))]


def test_text_outside_the_page_is_not_read() -> None:
    assert _lines(Page().text(60, -40, "Cut off").text(60, 40, "Shown"))[0].text == "Shown"


def test_a_page_that_does_not_load_is_a_parse_error(
    tmp_path: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "broken.pdf"  # type: ignore[operator]
    path.write_bytes(pdf_bytes([Page().text(50, 50, "REQ-001: One.")]))

    def fail(_document: object, _number: int) -> None:
        raise PdfParseError("Failed to extract characters.")

    monkeypatch.setattr("app.ingestion.parsers.pdf_parser.page_lines", fail)
    with pytest.raises(DocumentParseError, match="corrupted"):
        PDFParser().parse(str(path))


def _drawn(text: str, **extra: object) -> TextChar:
    """A character as PDF Oxide reports it, at (60, 100) from the page's bottom left."""
    values: dict[str, object] = {
        "char": text,
        "origin_x": 60.0,
        "origin_y": 100.0,
        "bbox": (60.0, 100.0, 5.0, 10.0),
        "font_size": 10.0,
        "font_ascent": 0.9,
        "font_descent": -0.2,
        "matrix": (1.0, 0.0, 0.0, 1.0, 60.0, 100.0),
    }
    values.update(extra)
    return SimpleNamespace(**values)  # type: ignore[return-value]


def _read(char: TextChar) -> pdf_lines._Char:
    (read,) = pdf_lines._chars([char], pdf_lines._Turn(0, 0, 0, 595, 842))
    return read


def test_a_ligature_is_read_as_its_letters() -> None:
    assert _read(_drawn("ﬁ")).text == "fi"


@pytest.mark.parametrize(("ascent", "descent"), [(None, None), (0.0, 0.0), (0.9, 0.0), (3.0, -1.0)])
def test_a_font_without_its_own_extent_gets_a_usual_one(
    ascent: float | None, descent: float | None
) -> None:
    box = _read(_drawn("a", font_ascent=ascent, font_descent=descent, matrix=None)).box

    assert box == pytest.approx((60, 742 - 8, 65, 742 + 2))


def test_a_sideways_character_has_the_box_it_covers() -> None:
    char = _read(
        _drawn("a", matrix=(0.0, 1.0, -1.0, 0.0, 60.0, 100.0), bbox=(50.0, 100.0, 10.0, 5.0))
    )

    assert char.angle == 270
    assert char.box == pytest.approx((60 - 9, 742 - 5, 60 + 2, 742))


def test_a_crop_box_counts_only_where_it_shows_a_part_of_the_page() -> None:
    media = (0.0, 0.0, 595.0, 842.0)

    assert pdf_lines._overlap(media, (-10, 100, 900, 700)) == (0, 100, 595, 700)
    assert pdf_lines._overlap(media, (600, 0, 700, 842)) == media


def test_text_outside_the_crop_box_is_not_read() -> None:
    page = Page().text(60, 100, "Printer mark").text(60, 400, "Shown")
    with PdfDocument.from_bytes(pdf_bytes([page])) as document:
        document.set_page_crop_box(0, 0, 0, 595, 700)
        cropped = document.to_bytes()
    with PdfDocument.from_bytes(cropped) as document:
        lines, height = page_lines(document, 0)

    assert [line.text for line in lines] == ["Shown"]
    assert height == 700


def test_lines_of_spaces_are_left_out_and_turned_text_is_a_block_of_its_own() -> None:
    assert _lines(Page().text(60, 100, "   ")) == []
    assert not pdf_lines._continues_block([_char("a", 0)], [_char("b", 0, angle=90)])
