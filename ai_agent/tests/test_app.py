import asyncio
import functools
import json

import pytest
from fastapi.testclient import TestClient
from mcp import Client

from ai_agent.agent.history import ChatStore
from ai_agent.agent.run_agent import run_agent
from ai_agent.agent.tools import Toolbox
from ai_agent.app import server
from ai_agent.mcp_server.server import build_server
from ai_agent.tests.fakes import FakeClient, reply, tool_call
from semantic.drift import load_model


@pytest.fixture
def con(gold_con):
    gold_con.execute("USE gold.main")
    return gold_con


def test_ask_streams_answers(con, tmp_path, monkeypatch):
    client = FakeClient(
        reply(tool_calls=[tool_call("query_metric", {"metrics": ["sessions"]})]),
        reply("179 sessions on 2016-11-25."),
    )
    fake = functools.partial(
        run_agent, client=client, con=con, store=ChatStore(tmp_path / "c.json"), catalog="gold.main"
    )
    monkeypatch.setattr(server, "run_agent", fake)
    response = TestClient(server.app).post(
        "/api/ask", json={"question": "Sessions?", "chat_id": "c", "user": "u"}
    )
    events = [e for e in response.text.split("\n\n") if e]
    assert events[-1].startswith("event: done")
    answer = json.loads(events[-2].removeprefix("data: "))
    assert answer["text"] == "179 sessions on 2016-11-25."
    assert answer["rows"] == [{"sessions": 179}] and answer["steps"][0]["tool"] == "query_metric"


def test_page_served():
    page = TestClient(server.app).get("/").text
    assert "<title>GA analyst</title>" in page and "/api/ask" in page


def mcp_server(con):
    return build_server(lambda: Toolbox(con, load_model(), catalog="gold.main"))


def test_mcp_lists_tools(con):
    async def listed():
        async with Client(mcp_server(con)) as client:
            return await client.list_tools()

    tools = asyncio.run(listed())
    assert sorted(t.name for t in tools.tools) == sorted(
        [
            "list_metrics",
            "describe_dataset",
            "query_metric",
            "sample_values",
            "run_readonly_sql",
            "explain_result",
        ]
    )


def test_mcp_query_metric(con):
    async def called():
        async with Client(mcp_server(con)) as client:
            ok = await client.call_tool("query_metric", {"metrics": ["sessions"]})
            no = await client.call_tool("run_readonly_sql", {"sql": "DROP TABLE fct_sessions"})
            return ok, no

    result, refused = asyncio.run(called())
    assert json.loads(result.content[0].text)["rows"] == [{"sessions": 179}]
    assert "error" in json.loads(refused.content[0].text)
