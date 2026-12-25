"""Export rendering edges (Bansil — US-41, US-59, US-61, FR-74, FR-107, DR-22, DR-25).

The Markdown subset's block switches, rules and unknown blocks in DOCX and PDF, the SRS title page
of an overridden readiness check and of an unaccepted AI draft, and an empty open-items report.
"""

import io
import uuid
from datetime import UTC, datetime

import pytest
from docx import Document as DocxDocument
from pdf_oxide import PdfDocument

from app.export import markdown, open_items, srs_docx, srs_pdf, template
from app.export.markdown import Block, parse
from app.models.srs import SrsDocument, SrsSection
from tests.pdfs import pdf_text

pytestmark = pytest.mark.unit


def test_a_quote_ends_a_paragraph_and_a_bullet_list() -> None:
    blocks = parse("Intro line\n> quoted\n- item\n> again")

    assert [(b.kind, b.text, b.items) for b in blocks] == [
        ("paragraph", "Intro line", []),
        ("quote", "quoted", []),
        ("bullets", "", ["item"]),
        ("quote", "again", []),
    ]


def test_rules_bullets_after_a_paragraph_and_continuation_lines() -> None:
    blocks = parse("Para\n- first\n  wrapped on\n- second\n***\n---")

    assert [(b.kind, b.text, b.items) for b in blocks] == [
        ("paragraph", "Para", []),
        ("bullets", "", ["first wrapped on", "second"]),
        ("rule", "", []),
        ("rule", "", []),
    ]


def test_rules_render_in_docx_and_pdf() -> None:
    text = "# Title\n\nBefore\n\n---\n\nAfter"

    paragraphs = [
        p.text for p in DocxDocument(io.BytesIO(srs_docx.render(text, title="T"))).paragraphs
    ]
    assert paragraphs == ["Title", "Before", "", "After"]
    assert ("rule", None) in srs_pdf.to_blocks(text)
    assert "Before After" in pdf_text(srs_pdf.render(text, title="T"))


def test_an_unknown_block_kind_renders_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    odd = Block("table", "cells")  # type: ignore[arg-type]
    monkeypatch.setattr(srs_docx, "parse", lambda _md: [odd])
    monkeypatch.setattr(srs_pdf, "parse", lambda _md: [odd])

    document = DocxDocument(io.BytesIO(srs_docx.render("x", title="T")))
    assert all("cells" not in p.text for p in document.paragraphs)
    assert srs_pdf.to_blocks("x") == []
    assert "cells" not in pdf_text(srs_pdf.render("x", title="T"))


def test_a_pdf_keeps_its_title_long_words_and_other_scripts() -> None:
    long_word = "x" * 300
    title = "Clinic – Приёмная ≥ 1"

    data = srs_pdf.render(f"# Heading\n\n> {long_word}\n\n> Вход ≤ 5 с", title=title)

    with PdfDocument.from_bytes(data) as document:
        information = document.metadata
        assert information["title"] == title
        assert information["author"] == "CohereSpace"
        assert [round(side) for side in document.page_media_box(0)] == [0, 0, 595, 842]
        chars = document.extract_chars(0)
    # Wrapped, not cut off at the margin.
    assert sum(c.char == "x" for c in chars) == 300
    assert max(c.origin_x + c.rendered_advance for c in chars) <= 595 - 54 + 1
    text = pdf_text(data)
    assert "Вход ≤ 5 с" in text
    assert f"{title} — page 1 of 1" in text


def test_a_pdf_prints_typst_code_as_text() -> None:
    code = '#read("/etc/passwd") $x$ @ref *b* <a> \\ // [z] #import "@preview/a:1.0.0"'

    text = pdf_text(srs_pdf.render(f"# {code}\n\n{code}\n\n- {code}\n\n> {code}", title=code))

    assert text.count(code) == 5  # the four blocks and the page footer


def test_a_pdf_quote_keeps_its_line_breaks_and_indents() -> None:
    with PdfDocument.from_bytes(srs_pdf.render("> one\n>   two\n>\n> a\tb", title="T")) as document:
        chars = document.extract_chars(0, reading_order="content_stream")
    place = {c.char: (c.origin_x, c.origin_y) for c in chars if c.char.strip() and c.origin_y > 100}

    assert place["w"][0] > place["n"][0]  # "two" is set in
    assert place["n"][1] > place["w"][1] > place["a"][1]
    assert place["b"][0] - place["a"][0] > 10


def _document(**extra: object) -> SrsDocument:
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "project_id": uuid.uuid4(),
        "baseline_revision": 3,
        "status": "draft",
    }
    values.update(extra)
    return SrsDocument(**values)


def _section(**extra: object) -> SrsSection:
    values: dict[str, object] = {
        "key": "1.1_purpose",
        "order": 1,
        "title": "1.1 Purpose",
        "kind": "narrative",
        "body": "Why.",
        "source": "llm",
        "status": "pending",
    }
    values.update(extra)
    return SrsSection(**values)


def test_an_overridden_draft_says_so_and_marks_unaccepted_ai_text() -> None:
    document = _document(override_reason="Pilot deadline")
    sections = [
        _section(),
        _section(key="1.2_scope", order=2, title="1.2 Scope", status="accepted"),
        _section(key="1.4_references", order=3, title="1.4 References", source="system"),
    ]

    text = template.srs_markdown(
        document, sections, project_name="Clinic", baseline_label=None, published_by=None,
        excluded={},
    )  # fmt: skip

    assert "**SRS draft** · Baseline revision 3\n" in text
    assert (
        "_Generated with open items (readiness overridden: Pilot deadline); see Appendix B._"
        in text
    )
    assert "### 1.1 Purpose (AI draft — not yet accepted)" in text
    assert "### 1.2 Scope\n" in text
    assert "### 1.4 References\n" in text


def test_a_published_srs_never_marks_ai_text_as_a_draft() -> None:
    document = _document(
        status="published",
        version_label="v1.1",
        published_at=datetime(2027, 1, 3, tzinfo=UTC),
    )

    text = template.srs_markdown(
        document, [_section()], project_name="Clinic", baseline_label="v1", published_by=None,
        excluded={},
    )  # fmt: skip

    assert "**SRS v1.1** · Baseline revision 3 (snapshot “v1”) · Published 03 Jan 2027\n" in text
    assert "### 1.1 Purpose\n" in text
    assert "not yet accepted" not in text


def test_an_empty_open_items_report_says_none_everywhere() -> None:
    report = open_items.OpenItems(
        project_name="Clinic",
        baseline_revision=2,
        baseline_label=None,
        generated_at=datetime(2027, 1, 3, 9, 30, tzinfo=UTC),
    )

    text = open_items.to_markdown(report)

    assert "**For baseline revision 2** · generated 03 Jan 2027 09:30 UTC" in text
    assert text.count("_None._") == 5
    assert open_items._label(None) == "?"


def test_quote_lines_keeps_blank_lines_verbatim() -> None:
    assert markdown.quote_lines("a\n\nb") == "> a\n>\n> b"
    assert markdown.quote_lines("") == ">"
