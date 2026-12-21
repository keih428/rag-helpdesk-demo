# API image. The embedding model, the cross-encoder and the index are baked in at build time,
# so the container needs no network access at runtime (unless LLM mode is enabled).
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.10 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    HELPDESK_EMBED_CACHE=/app/.cache/fastembed \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --extra llm --no-install-project

COPY app ./app
COPY scripts ./scripts
COPY widget ./widget
COPY data/docs ./data/docs
RUN python scripts/reindex.py --full \
 && python -c "from app.rerank import get_reranker; from app.config import get_settings as s; get_reranker(s().reranker, s().embed_cache)"

RUN useradd --create-home --uid 10001 helpdesk && chown -R helpdesk /app/data
USER helpdesk
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
