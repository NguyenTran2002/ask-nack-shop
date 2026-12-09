# The API (ARCHITECTURE.md Sections 8 and 9): FastAPI on uvicorn, one process, as a non-root user.
# Cloud Run sets PORT (8080). `make deploy-api` builds it with Cloud Build (docker/deploy.py); locally:
#   docker build -f docker/api.Dockerfile -t flow-api .
#
# The context is the repo root and only named paths are copied. A deploy builds from `git archive
# HEAD`, so nothing git-ignored can reach its image; a local build copies whatever sits in those
# folders. Plain Dockerfile syntax (no BuildKit-only features), so Cloud Build's docker step and a
# local build agree.
#
# Base images are pinned by exact tag and digest (the multi-platform index, so amd64 and arm64 both
# resolve). To bump one: `docker buildx imagetools inspect <image>:<new tag>`, copy its Digest.

ARG PYTHON_IMAGE=python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

FROM ghcr.io/astral-sh/uv:0.11.29@sha256:eb2843a1e56fd9e30c7276ce1a52cba86e64c7b385f5e3279a0e08e02dd058fc AS uv

# Stage 1: the virtual environment, exactly as uv.lock pins it, without the dev group.
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
WORKDIR /app
# Dependencies first, so a code change doesn't reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
# The project installs editable (uv's default): nackshop.testing finds fixtures/ from the source
# path, so the code stays at /app/src. Compiled here, since the runtime user can't write there.
RUN uv sync --locked --no-dev && python -m compileall -q src

# Stage 2: the runtime, on the same Python image (the venv points at its interpreter), without uv.
FROM ${PYTHON_IMAGE}
RUN groupadd --system --gid 10001 nack \
    && useradd --system --uid 10001 --gid nack --no-create-home --home-dir /nonexistent \
       --shell /usr/sbin/nologin nack
WORKDIR /app
# Owned by root, so the API can read its code but never change it.
COPY --from=build /app /app
# Read at runtime from the working directory: the color tables that fill product cards
# (`color_tables`), and the fixture catalogs behind RETRIEVER=fixture.
COPY manifests/colors-project-2020.jsonl manifests/colors-extended-2023.jsonl ./manifests/
COPY fixtures ./fixtures
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PORT=8080
USER nack
EXPOSE 8080
# exec: uvicorn is PID 1 and gets Cloud Run's SIGTERM. One worker: the rate limiter and the budget
# flag live in memory, and the deploy runs one instance (F33).
CMD ["sh", "-c", "exec uvicorn --factory nackshop.api.app:create_app --host 0.0.0.0 --port \"$PORT\""]
