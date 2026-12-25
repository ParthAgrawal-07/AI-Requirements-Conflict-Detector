"""Lines, words and blocks put together from PDFium's characters (US-02, FR-03)."""

from dataclasses import replace

import pypdfium2 as pdfium
import pytest

from app.ingestion.errors import DocumentParseError
from app.ingestion.parsers import pdf_lines
from app.ingestion.parsers.pdf_layout import Line
from app.ingestion.parsers.pdf_lines import PDFIUM_LOCK, page_lines
from app.ingestion.parsers.pdf_parser import PDFParser
from tests.pdfs import HEIGHT, Page, pdf_bytes

pytestmark = pytest.mark.unit


def _lines(page: Page) -> list[Line]:
    with PDFIUM_LOCK, pdfium.PdfDocument(pdf_bytes([page])) as document:
        return page_lines(document[0])[0]


def _char(text: str, start: float, **extra: object) -> pdf_lines._Char:
    values: dict[str, object] = {
        "text": text,
        "box": (start, 0.0, start + 5, 10.0),
        "start": start,
        "end": start + 5,
        "across": 8.0,
        "angle": 0,
        "size": 10.0,
        "space_before": False,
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
    assert _texts([_char("a", 0), _char("b", 6, space_before=True)]) == ["a b"]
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
    [("\x02", "-"), ("\t", " "), ("\u200b", ""), ("\ufeff", ""), ("\x07", ""), ("é", "é")],
)
def test_characters_are_cleaned(raw: str, text: str) -> None:
    assert pdf_lines._clean(raw) == text


@pytest.mark.parametrize("turned", [0, 90, 180, 270])
def test_a_page_with_sideways_text_is_read_the_way_the_text_runs(turned: int) -> None:
    page = Page(turned=turned).text(60, 200, "REQ-001").text(160, 200, "Log in")
    page.text(60, 300, "REQ-002").text(160, 300, "Log out")
    with PDFIUM_LOCK, pdfium.PdfDocument(pdf_bytes([page])) as document:
        lines, height = page_lines(document[0])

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

    def fail(_page: object) -> None:
        raise pdfium.PdfiumError("Failed to load page.")

    monkeypatch.setattr("app.ingestion.parsers.pdf_parser.page_lines", fail)
    with pytest.raises(DocumentParseError, match="corrupted"):
        PDFParser().parse(str(path))


def test_a_ligature_is_read_as_its_letters(monkeypatch: pytest.MonkeyPatch) -> None:
    # PDFium gives the "fi" glyph as two characters in one place.
    monkeypatch.setattr(pdf_lines, "_characters", lambda _page: [(0, "f"), (0, "i"), (1, "t")])

    (line,) = _lines(Page().text(60, 100, "Wt"))

    assert line.text == "fit"
    assert len(line.words) == 1


def test_a_character_outside_the_basic_plane_is_one_character(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    codes = [0xDD12, 0xD83D, 0xDD12, 0x41]  # half a pair on its own, a lock, "A"
    monkeypatch.setattr(pdf_lines.pdfium_c, "FPDFText_GetUnicode", lambda _page, i: codes[i])

    class TextPage:
        def count_chars(self) -> int:
            return len(codes)

    assert list(pdf_lines._characters(TextPage())) == [(2, "\U0001f512"), (3, "A")]


@pytest.mark.parametrize("missing", ["FPDFTextObj_GetFont", "FPDFFont_GetDescent"])
def test_a_font_without_its_own_extent_gets_a_usual_one(
    missing: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pdf_lines.pdfium_c, missing, lambda *_args: None)

    (line,) = _lines(Page().text(60, 100, "Login", 10))

    assert (line.y0, line.y1) == (pytest.approx(92, abs=0.2), pytest.approx(102, abs=0.2))


def test_lines_of_spaces_are_left_out_and_turned_text_is_a_block_of_its_own() -> None:
    assert _lines(Page().text(60, 100, "   ")) == []
    assert not pdf_lines._continues_block([_char("a", 0)], [_char("b", 0, angle=90)])
