"""The analyst's data tools as an MCP server (stdio), for any MCP client (Claude Desktop, IDEs).

Same Toolbox, same guards, same read-only role as the chat page; ask_user is left out because
the client asks its own user. Every call is logged (ai_agent/.logs/events.jsonl).
Run: make mcp, or python -m ai_agent mcp.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from mcp.server.mcpserver import MCPServer

from ai_agent.agent import db
from ai_agent.agent.guards import log_event
from ai_agent.agent.tools import SPEC_BY_NAME, Toolbox
from semantic.drift import load_model

INSTRUCTIONS = (
    "Google Analytics 360 sample (Google Merchandise Store), Oct 2016 to Jan 2017. Use "
    "list_metrics and query_metric for numbers; run_readonly_sql answers are not governed metrics."
)


def build_server(make_toolbox: Callable[[], Toolbox] | None = None) -> MCPServer:
    """An MCP server over one Toolbox, created on the first call.

    Each call opens Gold again, so a server left running moves on to the newest tested version.

    The MCP SDK runs tools on worker threads; one lock keeps calls in turn on the one connection.
    shortcut: calls run one at a time, enough for one client; use a cursor per call for more.
    """
    box: list[Toolbox] = []
    lock = threading.Lock()

    def run(name: str, **args) -> dict:
        started = time.monotonic()
        with lock:
            if not box:
                box.append(make_toolbox() if make_toolbox else Toolbox(db.connect(), load_model()))
            elif not make_toolbox:
                box[0].con.close()
                box[0].con, box[0]._range = db.connect(), None
            result = box[0].call(name, {k: v for k, v in args.items() if v is not None})
            box[0].calls.clear()  # explain_result reads last_query; the call list would only grow
        log_event(
            via="mcp",
            tool=name,
            sql=result.get("sql"),
            rows=len(result.get("rows") or []),
            ok="error" not in result,
            latency_ms=round((time.monotonic() - started) * 1000),
        )
        return result

    server = MCPServer(name="ga-analyst", instructions=INSTRUCTIONS)
    server._agent_run = run  # for tests

    def doc(name: str) -> str:
        return SPEC_BY_NAME[name]["function"]["description"]

    @server.tool(description=doc("list_metrics"))
    def list_metrics() -> dict:
        return run("list_metrics")

    @server.tool(description=doc("describe_dataset"))
    def describe_dataset(dataset: str) -> dict:
        return run("describe_dataset", dataset=dataset)

    @server.tool(description=doc("query_metric"))
    def query_metric(
        metrics: list[str],
        group_by: list[str] | None = None,
        filters: dict[str, list[str]] | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> dict:
        return run(
            "query_metric",
            metrics=metrics,
            group_by=group_by,
            filters=filters,
            start=start,
            end=end,
        )

    @server.tool(description=doc("sample_values"))
    def sample_values(field: str) -> dict:
        return run("sample_values", field=field)

    @server.tool(description=doc("run_readonly_sql"))
    def run_readonly_sql(sql: str) -> dict:
        return run("run_readonly_sql", sql=sql)

    @server.tool(description=doc("explain_result"))
    def explain_result() -> dict:
        return run("explain_result")

    return server


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
