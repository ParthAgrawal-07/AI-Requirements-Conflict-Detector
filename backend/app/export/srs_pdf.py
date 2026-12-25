"""PDF rendering of an export (Bansil — US-41, FR-74, FR-107), with WeasyPrint.

The Markdown blocks become simple, escaped HTML that WeasyPrint lays out on A4 pages with page
numbers in the footer. Requirement statements (block quotes) keep their text exactly as stored.

WeasyPrint draws text with Pango and the fonts installed on the machine; the Docker image installs
both (backend/Dockerfile). A script without an installed font prints as empty boxes.
"""

import html
from typing import Any

from app.export.markdown import Run, parse, runs

CSS = """
@page { size: A4; margin: 54pt 54pt 72pt;
        @bottom-left { content: string(title) " — page " counter(page) " of " counter(pages);
                       font-family: "Liberation Sans", "Noto Sans", sans-serif; font-size: 8pt; } }
body { font-family: "Liberation Sans", "Noto Sans", sans-serif; font-size: 10.5pt;
       line-height: 1.35; margin: 0; string-set: title attr(data-title);
       font-variant-ligatures: none; overflow-wrap: anywhere; }
h1 { font-size: 18pt; margin-bottom: 6pt; }
h2 { font-size: 14pt; margin-top: 14pt; }
h3 { font-size: 12pt; margin-top: 10pt; }
h4 { font-size: 11pt; margin-top: 8pt; }
h1, h2, h3, h4 { break-after: avoid; }
blockquote { margin: 1em 0 1em 12pt; padding-left: 8pt; border-left: 2pt solid #999999;
             white-space: pre-wrap; }
li { margin-bottom: 2pt; }
"""


def _inline(items: list[Run]) -> str:
    out = []
    for run in items:
        text = html.escape(run.text)
        if run.bold:
            text = f"<b>{text}</b>"
        if run.italic:
            text = f"<i>{text}</i>"
        out.append(text)
    return "".join(out)


def to_html(markdown: str) -> str:
    parts: list[str] = []
    for block in parse(markdown):
        if block.kind == "heading":
            parts.append(f"<h{block.level}>{html.escape(block.text)}</h{block.level}>")
        elif block.kind == "paragraph":
            parts.append(f"<p>{_inline(runs(block.text))}</p>")
        elif block.kind == "bullets":
            items = "".join(f"<li>{_inline(runs(item))}</li>" for item in block.items)
            parts.append(f"<ul>{items}</ul>")
        elif block.kind == "quote":
            parts.append(f"<blockquote>{html.escape(block.text)}</blockquote>")
        elif block.kind == "rule":
            parts.append("<hr/>")
    return "\n".join(parts)


def _refuse_url(url: str) -> dict[str, Any]:
    """Exports hold text only, so nothing in one may make the server open an address or a file."""
    raise ValueError("An export does not load anything.")


def render(markdown: str, *, title: str) -> bytes:
    # Imported here: it loads Pango, which only the PDF export needs.
    from weasyprint import CSS as Stylesheet
    from weasyprint import HTML

    name = html.escape(title)
    page = (
        f'<html><head><title>{name}</title><meta name="generator" content="CohereSpace"></head>'
        f'<body data-title="{name}">{to_html(markdown)}</body></html>'
    )
    document = HTML(string=page, url_fetcher=_refuse_url)
    return bytes(document.write_pdf(stylesheets=[Stylesheet(string=CSS)]))
