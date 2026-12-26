# Third-party notices

CohereSpace is [all rights reserved](LICENSE), but it uses other people's work. Each item below belongs
to its authors and stays under its own license. The lists cover what CohereSpace uses directly at run time.
The full set, with exact versions, is in [`backend/requirements.lock`](backend/requirements.lock) and
[`frontend/package-lock.json`](frontend/package-lock.json).

## Shipped in this repository

| Item | License |
|---|---|
| Instrument Sans font | SIL Open Font License 1.1, [text](frontend/public/brand/fonts/instrument-sans-LICENSE.txt) |
| Newsreader font | SIL Open Font License 1.1, [text](frontend/public/brand/fonts/newsreader-LICENSE.txt) |

## Web app

| License | Packages |
|---|---|
| MIT | React, React DOM, React Router, React Flow, TanStack Query, TanStack Virtual, Cytoscape.js |
| ISC | qrcode.react |

## Server

| License | Packages |
|---|---|
| LGPL with exceptions | psycopg2-binary |
| MIT | FastAPI, Pydantic, pydantic-settings, PyJWT, argon2-cffi, SQLAlchemy, Alembic, pgvector, redis-py, sentry-sdk, azure-storage-blob, python-docx, spaCy |
| BSD-3-Clause | Uvicorn, Celery |
| Apache-2.0 | OpenTelemetry SDK and OTLP exporter, python-multipart, google-genai, groq, sentence-transformers, Typst (writes PDF exports) |
| Several permissive licenses | PyTorch (Apache-2.0, BSD, MIT and others), cryptography (Apache-2.0 or BSD-3-Clause), PDF Oxide (MIT or Apache-2.0; reads uploaded PDFs), prometheus-client (Apache-2.0 and BSD-2-Clause) |
| Unlicense | email-validator |

Typst brings its own fonts (Libertinus and New Computer Modern among them, under the SIL Open Font License 1.1
and the GUST Font License) and one small library under the Mozilla Public License 2.0, `option-ext`. PDF Oxide
brings character tables from Adobe (BSD-3-Clause). The server's Docker image also installs the Liberation, Noto
and Droid Fallback fonts (SIL Open Font License 1.1 and Apache-2.0) from Debian.

## AI models

| Item | License |
|---|---|
| `sentence-transformers/all-MiniLM-L6-v2` | Apache-2.0 |
