"""PDF rendering of an export (Bansil — US-41, FR-74, FR-107), with Typst.

The Markdown blocks go to a fixed Typst template as data, never as Typst code, so nothing an export
says can change its layout or make the server open a file or an address. Requirement statements
(block quotes) keep their text exactly as stored.

Typst uses the fonts installed on the machine; the Docker image installs them (backend/Dockerfile).
A script without an installed font prints as empty boxes.
"""

import json
from typing import Any

from app.export.markdown import parse, runs

TEMPLATE = r"""
#let data = json(bytes(sys.inputs.data))
#set document(title: data.title, author: "CohereSpace")
#set page(
  paper: "a4",
  margin: (x: 54pt, top: 54pt, bottom: 72pt),
  footer: context text(8pt)[#data.title — page #counter(page).display() of #counter(page).final().first()],
)
// "Libertinus Serif" comes with Typst: text shows even where no font is installed.
#set text(
  font: ("Liberation Sans", "Noto Sans", "Libertinus Serif"),
  size: 10.5pt, ligatures: false, hyphenate: false,
)
#set par(leading: 0.6em, spacing: 1.1em)
#show heading: set text(weight: "bold")
#show heading: it => {
  let (size, above) = ((18pt, 0pt), (14pt, 18pt), (12pt, 15pt), (11pt, 13pt)).at(it.level - 1)
  block(above: above, below: 9pt, sticky: true, text(size, it.body))
}
// A word wider than a line (a long address) may break anywhere instead of running off the page.
// Scripts written without spaces are left out: Typst knows where their lines may end.
#show regex("[\p{Latin}\p{Greek}\p{Cyrillic}\p{N}\p{P}\p{S}]{25,}"): it => context {
  if measure(it.text).width <= 420pt { it } else { it.text.clusters().map(box).join() }
}
#let inline(runs) = for (words, bold, italic) in runs {
  let words = if bold { strong(words) } else { words }
  if italic { emph(words) } else { words }
}
#for block-data in data.blocks {
  let (kind, content) = block-data
  if kind == "heading" { heading(level: content.level, content.text) }
  else if kind == "paragraph" { par(inline(content)) }
  else if kind == "bullets" { list(tight: false, spacing: 0.8em, ..content.map(inline)) }
  else if kind == "quote" {
    block(inset: (left: 8pt, y: 2pt), stroke: (left: 2pt + rgb("#999999")), content)
  }
  else if kind == "rule" { line(length: 100%, stroke: 0.5pt) }
}
"""


def _runs(text: str) -> list[tuple[str, bool, bool]]:
    return [(run.text, run.bold, run.italic) for run in runs(text)]


def to_blocks(markdown: str) -> list[tuple[str, Any]]:
    """The export as (kind, content) pairs for the template."""
    blocks: list[tuple[str, Any]] = []
    for block in parse(markdown):
        if block.kind == "heading":
            blocks.append(("heading", {"level": block.level, "text": block.text}))
        elif block.kind == "paragraph":
            blocks.append(("paragraph", _runs(block.text)))
        elif block.kind == "bullets":
            blocks.append(("bullets", [_runs(item) for item in block.items]))
        elif block.kind == "quote":
            blocks.append(("quote", block.text.expandtabs(4)))
        elif block.kind == "rule":
            blocks.append(("rule", None))
    return blocks


def render(markdown: str, *, title: str) -> bytes:
    # Imported here: only the PDF export needs it, and it is large.
    import typst

    data = json.dumps({"title": title, "blocks": to_blocks(markdown)})
    return typst.compile(TEMPLATE.encode(), sys_inputs={"data": data})
