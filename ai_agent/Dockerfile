# The AI analyst: chat page (FastAPI) and MCP server. Build context: the repository root.
FROM python:3.12.16-slim

ENV HOME=/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY ai_agent/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 # DuckDB's extensions, installed now so the agent never downloads them; readable by any user.
 && python -c "import duckdb; c = duckdb.connect(); [c.install_extension(e) for e in ('ducklake', 'httpfs', 'postgres')]" \
 && chmod -R a+rX /app/.duckdb

# Only what the agent reads: its code, the Ossie file and the compiler.
COPY semantic/__init__.py semantic/drift.py semantic/compile.py semantic/ga_analytics.ossie.yaml semantic/
COPY ai_agent/ ai_agent/

EXPOSE 8501
CMD ["python", "-m", "ai_agent", "serve"]
