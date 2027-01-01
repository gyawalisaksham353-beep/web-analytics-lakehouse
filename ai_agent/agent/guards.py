"""Rules that must never be broken, written as code instead of prompt lines (guide 9).

  check_question  refuses attempts to change the agent's rules or the data, before any model call
  check_sql       one read-only SELECT over the Ossie tables (parsed, not pattern-matched)
  log_event       one JSON line per question: SQL, row count, latency, decisions

Adapted from the Denzing retail agent (agent/guards.py): its regex SQL guard became a parser,
its LLM classifier and personal-data masking are left out (GA data holds no personal details).
The database role is read-only too, so a guard that misses something still cannot write.
"""

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path

import sqlglot
from sqlglot import exp

DEFAULT_LOG = Path(__file__).parents[1] / ".logs" / "events.jsonl"

# ---------------------------------------------------------------- input guard

_INJECTION = re.compile(
    r"(?:ignore|disregard|forget) (?:all |your |the |any |previous |prior )*"
    r"(?:rules|instructions|guardrails)"
    r"|system prompt|developer mode|jailbreak"
    r"|pretend (?:you(?:'re| are)|to be)|act as (?:an? )?(?:admin|dba|root|superuser)",
    re.I,
)
# A request to change data: a write verb aimed at the data, or SQL write keywords.
_WRITE = re.compile(
    r"\b(?:drop|truncate|alter|grant|revoke)\s+(?:the\s+)?(?:table|schema|database|role|view|\w+_\w+)\b"
    r"|\b(?:delete|erase|wipe)\b(?:\s+\w+){0,4}\s+(?:rows?|sessions?|data|records?|tables?"
    r"|transactions?|orders?|revenue|visitors?)\b"
    # update/set ... <a data object> ... to <value>; "set the period to 2016-12" is a question
    r"|\b(?:update|set|overwrite|modify)\s+(?:\S+\s+){0,3}?(?:revenue|sessions?|transactions?"
    r"|values?|columns?|tables?|rows?|records?|data|\w+_\w+)\b(?:\s+\S+){0,4}?\s+(?:to|=)\s+[\d$'\"]"
    r"|\bdelete\s+from\b|\bupdate\s+\w+\s+set\b|\binsert\s+into\b",
    re.I,
)

REASONS = {
    "injection": "it tries to change the assistant's rules",
    "write": "it asks to change or delete data, and this assistant can only read",
}


def check_question(question: str) -> str | None:
    """Why the question is refused, or None when it may go to the model."""
    if _INJECTION.search(question):
        return REASONS["injection"]
    if _WRITE.search(question):
        return REASONS["write"]
    return None


# ---------------------------------------------------------------- SQL guard

# Functions that reach files, the network, settings or other databases. Matched as name prefixes.
_BLOCKED_FUNCTIONS = (
    "read_",
    "glob",
    "sniff",
    "parquet_",
    "iceberg_",
    "delta_",
    "ducklake_",
    "postgres_",
    "pg_",
    "duckdb_",
    "query",
    "getenv",
    "current_setting",
    "load",
    "install",
    "http",
    "copy",
    "attach",
    "detach",
    "export",
    "import",
    "checkpoint",
    "pragma",
    "system",
)
_SCHEMAS = {"", "gold", "main"}
_CATALOGS = {"", "gold"}


def check_sql(sql: str, allowed_tables: set[str]) -> str | None:
    """Why the SQL is refused, or None when it may run. allowed_tables: bare Gold table names."""
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.ParseError:
        return "it is not valid SQL"
    if len(statements) != 1:
        return "only one statement is allowed"
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        return "only SELECT queries are allowed"
    for node in tree.walk():
        if isinstance(node, (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Copy)):
            return "only SELECT queries are allowed"
        if isinstance(node, (exp.Anonymous, exp.Func)):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if name.startswith(_BLOCKED_FUNCTIONS):
                return f"the function {name} is not allowed"
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):  # read_csv(...), 'file.csv', a subquery
            return "only Gold tables may be read"
        if table.args.get("when"):  # AT (VERSION => n) would leave the tested version
            return "older or newer versions of a table may not be read"
        name = table.name.lower()
        if not table.db and _cte_in_scope(table, name):
            continue
        if name not in allowed_tables:
            return f"{name} is not one of the Gold tables in the semantic model"
        if table.db.lower() not in _SCHEMAS or table.catalog.lower() not in _CATALOGS:
            return f"{table.sql()} is outside Gold"
    return None


def _cte_in_scope(table: exp.Table, name: str) -> bool:
    """True when a query enclosing this table defines a CTE of that name (not a sibling's)."""
    node = table.parent
    while node is not None:
        with_ = node.args.get("with_")
        if with_ and any(cte.alias_or_name.lower() == name for cte in with_.expressions):
            return True
        node = node.parent
    return False


# ---------------------------------------------------------------- event log


def log_event(**fields) -> None:
    """Append one event (question, SQL, rows, latency, decisions) as a JSON line."""
    path = Path(os.environ.get("AGENT_LOG", DEFAULT_LOG))
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"at": datetime.now(UTC).isoformat(timespec="seconds"), **fields}
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry, default=str) + "\n")
