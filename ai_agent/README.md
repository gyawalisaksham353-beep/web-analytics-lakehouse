# AI analyst

Ask questions about the Google Merchandise Store's traffic in plain English. The analyst answers
from Gold in the lakehouse (DuckLake) through governed metrics from the Ossie file
(`semantic/ga_analytics.ossie.yaml`), and shows the SQL, rows and dates behind every answer.

```
question ─► input guard ─► Groq model ⇄ tools ─► number check ─► answer + SQL + steps
               (refuses        │                    (flags numbers
               writes, rule    ├ list_metrics        no tool returned)
               changes)        ├ describe_dataset
                               ├ query_metric ── semantic/compile.py ─► Gold (DuckLake)
                               ├ sample_values
                               ├ run_readonly_sql ── SQL guard (sqlglot) ─► Gold (DuckLake)
                               ├ explain_result
                               └ ask_user
```

## Run it

1. Put a Groq key in `.env` (`GROQ_API_KEY=...`, free at console.groq.com). `GROQ_MODEL` lists the
   models to try, in order: on a rate limit the next one answers (free tier: 100 requests a day each).
2. `make bootstrap` creates the storage login. `make agent-role` once on an existing database volume (a new
   volume gets the role automatically).
3. Load data and let the `transform` DAG finish once without a failed day, then:

| Command | What it does |
|---|---|
| `make agent` | chat page at http://localhost:8501 |
| `make ask Q="What was revenue last month?"` | one question in the terminal |
| `make mcp` | the six data tools as an MCP server on stdio (`ask_user` stays with the client) |
| `make agent-eval` | the 25+ evaluation questions, report in `ai_agent/evals/report.md` |

MCP client config (Claude Desktop, IDEs): command `make`, args `["-s", "-C", "<repo path>", "mcp"]`.

## Which data it reads

Gold, at the last version whose tests all passed. `transform` saves that version number in
`gold.ops.tested_version`; the analyst looks it up for every question. A rebuild that is running or has
failed is never visible, and a finished one is used from the next question on. Power BI reads a separate
copy that also waits for `publish` and a refresh, so it can be older than the analyst, never half done.
Weekly maintenance keeps the tested version at any age.

## Safety, in layers

| Layer | Where | Stops |
|---|---|---|
| Two read-only logins, Gold only | `docker/postgres/agent-role.sql` (catalog), `docker/silo/policies/agent-gold-read.json` (files) | any write, and any other layer or database, even if every check below fails |
| DuckDB `READ_ONLY` attach, external access off | `agent/db.py` | files outside Gold, network, other databases |
| SQL guard (parsed by sqlglot) | `agent/guards.py` `check_sql` | more than one statement, non-SELECT, tables outside the model, other versions (`AT`), file/network/system functions |
| Input guard | `agent/guards.py` `check_question` | requests to change data or the rules, before any model call |
| Number check | `agent/loop.py` `unverified_numbers` | numbers in an answer that no tool returned are flagged |
| Limits | `agent/db.py`, `agent/loop.py` | 50 rows, 10 s per query, 6 tool calls per question |

Each question is logged to `ai_agent/.logs/events.jsonl`: question, tools, SQL, rows, latency,
tokens and the decision (answered, refused, error).

## Where things are

| Path | What |
|---|---|
| `agent/tools.py` | the tools; metrics come from the Ossie file, SQL from `semantic/compile.py` |
| `agent/prompts.py` | the brief (built from the Ossie file: names and meanings only, no formulas) and the dates note |
| `agent/loop.py` | the Groq tool loop and the number check |
| `agent/run_agent.py` | the one path every question takes (page, terminal, evaluation) |
| `agent/history.py` | each chat's last 6 messages, owner only, reset when new data is loaded |
| `app/` | FastAPI server and chat page |
| `mcp_server/` | the MCP server |
| `evals/` | evaluation questions, runner and last report |

Reused from the Denzing retail agent (the author's bootcamp project): the chat page
(`app/static/index.html`), the answer contract (`app/contract.py`), the server shape, and the
guard and tool patterns. The Claude Agent SDK and Snowflake were replaced by Groq and DuckDB.
