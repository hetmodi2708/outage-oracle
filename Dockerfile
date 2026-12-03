# Backend image: FastAPI + retrieval + generation, with the Chroma index and embedding model baked in.
FROM python:3.14-slim

# uv (same version as local dev)
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    HF_HOME=/app/.cache/huggingface \
    PYTHONUNBUFFERED=1

# 1. Dependencies first, so this slow layer is cached until uv.lock changes.
#    torch comes from the CPU-only index on Linux (see pyproject.toml).
#    --no-cache: don't keep uv's 1.5GB download cache inside the image.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
ENV PATH="/app/.venv/bin:$PATH"

# 2. Download the embedding model at build time, so the container never needs Hugging Face at runtime.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"
ENV HF_HUB_OFFLINE=1

# 3. App code + data (the Chroma index and structured incidents are not in git; they come from your machine)
COPY ingest/ ingest/
COPY retrieval/ retrieval/
COPY agent/ agent/
COPY backend/ backend/
COPY chroma/ chroma/
COPY data/structured/ data/structured/

# Run as a non-root user. Chroma needs write access to its folder (it opens SQLite in read-write mode).
RUN useradd --create-home --uid 1000 app && chown -R app:app chroma data
USER app

EXPOSE 8000
CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
