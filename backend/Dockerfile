# syntax=docker/dockerfile:1
#
# Multi-stage build. The "builder" stage has compilers available in case a dependency needs
# to build from source on a given platform (most of ours ship prebuilt wheels, but this keeps
# the build resilient rather than failing on whichever machine turns out to be the exception);
# only the resulting virtualenv is copied into the slim runtime stage — not the toolchain.
#
# This single image serves both the API and the Celery worker (docker-compose.yml picks the
# command); there is deliberately only one image to build, tag and scan.

FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

WORKDIR /build
COPY requirements*.txt requirements*.lock ./

# INSTALL_DEV=1 adds pytest, ruff and mypy (requirements-dev.lock) for `make test/lint/typecheck`,
# which run inside the compose `backend` container. Production builds leave it at 0.
ARG INSTALL_DEV=0

# sentence-transformers (Role 2) pulls PyTorch as a transitive dependency, which defaults to
# the CUDA build (~2 GB of nvidia-* packages) on Linux even though this service has no GPU.
# requirements-torch.txt pins the CPU-only build from PyTorch's own index. Everything else comes from
# the hashed lockfile (scripts/lock_requirements.sh), so the same commit always builds the same image;
# `pip check` fails the build if the two ever disagree.
RUN pip install -r requirements-torch.txt \
    && if [ "$INSTALL_DEV" = "1" ]; then \
        pip install --no-deps --require-hashes -r requirements-dev.lock; \
    else \
        pip install --no-deps --require-hashes -r requirements.lock; \
    fi \
    && pip check


# The embedding model is part of the image (ADR-40): the pinned revision, downloaded once here and
# proven to work offline, so no customer request waits for a download and an outage of the model hub
# cannot stop a release. Only the few files the installer imports are copied, so this layer is
# rebuilt when they or the packages change, not on every commit.
FROM builder AS models

COPY app/__init__.py app/
COPY app/core/__init__.py app/core/config.py app/core/errors.py app/core/
COPY app/embeddings/__init__.py app/embeddings/artifacts.py app/embeddings/
RUN python -m app.embeddings.artifacts install /opt/models


FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}" \
    MODEL_DIR=/opt/models

# libpq5: the runtime half of libpq-dev — psycopg2 needs it even with the prebuilt wheel.
# libpango*, libharfbuzz-subset0: WeasyPrint lays out PDF exports with them (app/export/srs_pdf.py).
# fonts-*: the scripts a requirement may be written in. Liberation is the main font; Noto and Droid
# Fallback cover Indian, Arabic, Chinese and other scripts, and emoji.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
        fonts-liberation fonts-noto-core fonts-droid-fallback fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 app \
    && useradd --uid 1000 --gid app --shell /bin/bash --create-home app

COPY --from=builder /opt/venv /opt/venv
COPY --from=models /opt/models /opt/models

WORKDIR /app
COPY --chown=app:app . .

# Fail the build, not a customer's export, when a library or the main font is missing.
RUN fc-list | grep -q LiberationSans-Regular \
    && python -c "from app.export.srs_pdf import render; assert render('# ok', title='ok')"

# The cache for optional models (NLI_MODEL), created here and owned by app so that a named volume
# mounted on it starts out writable (docker-compose.prod.yml keeps them across deploys).
RUN mkdir -p /data/uploads /home/app/.cache && chown app:app /data/uploads /home/app/.cache
VOLUME ["/data/uploads"]

USER app

# The API's check. Services that serve no HTTP (worker, beat) override it in docker-compose.yml.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/health', timeout=3)" || exit 1

EXPOSE 8000

ENTRYPOINT ["./entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
