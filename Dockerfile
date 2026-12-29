# Select public processed artifacts without copying local databases or secrets.
ARG REGULATIONS=all
FROM python:3.12-slim AS artifacts
ARG REGULATIONS
WORKDIR /inputs
COPY regulations/ regulations/
COPY data/ data/
COPY scripts/package_data.py scripts/
RUN python scripts/package_data.py /export --regulation "$REGULATIONS"

FROM python:3.12-slim

# uv (fast, reproducible installs)
COPY --from=ghcr.io/astral-sh/uv:0.11.18 /uv /usr/local/bin/uv

# Run as non-root uid 1000 (Hugging Face Spaces convention).
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/app/.venv/bin:/home/user/.local/bin:$PATH \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1
WORKDIR /home/user/app

# 1) Dependencies first (cached layer). --no-install-project: we run from source.
COPY --chown=user pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Bake the embedding model before copying code or data to reuse this layer.
COPY --chown=user src/retrieval/embed.py ./src/retrieval/embed.py
RUN python -c "from src.retrieval.embed import get_model; get_model()"
ENV HF_HUB_OFFLINE=1

# 2) App code.
COPY --chown=user src/ ./src/

COPY --chown=user regulations/ ./regulations/
ARG REGULATIONS
ENV REGULATIONS=$REGULATIONS GRAPH_BACKEND=embedded
COPY --from=artifacts --chown=user /export/data/ ./data/

EXPOSE 7860

# Liveness: Streamlit's built-in health endpoint (stdlib only; no curl in slim).
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:7860/_stcore/health', timeout=4).status == 200 else 1)"

# Boot: build the vector index + log a dependency health report, then start the
# app if the required vector index is healthy.
# Run from the venv directly: `uv run` would try to re-sync the project at startup.
CMD ["sh", "-c", "python -m src.app.health && exec streamlit run src/app/streamlit_app.py \
     --server.port=7860 --server.address=0.0.0.0 --server.headless=true \
     --server.enableCORS=false --server.enableXsrfProtection=false \
     --browser.gatherUsageStats=false --client.toolbarMode=viewer"]
