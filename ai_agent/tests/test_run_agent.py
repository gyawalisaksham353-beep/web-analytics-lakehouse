import asyncio

import groq
import httpx
import pytest

from ai_agent.agent.history import ChatStore
from ai_agent.agent.run_agent import run_agent
from ai_agent.tests.fakes import FakeClient, reply, tool_call


@pytest.fixture
def con(gold_con):
    gold_con.execute("USE gold.main")
    return gold_con


@pytest.fixture
def store(tmp_path):
    return ChatStore(tmp_path / "chats.json")


def ask(question, client, con, store, chat="c1", user="u1"):
    async def last():
        answers = [
            a
            async for a in run_agent(
                question, chat, user, client=client, con=con, store=store, catalog="gold.main"
            )
        ]
        return answers[-1]

    return asyncio.run(last())


def test_answer_carries_sql_rows_dates_and_steps(con, store):
    client = FakeClient(
        reply(tool_calls=[tool_call("query_metric", {"metrics": ["sessions", "revenue"]})]),
        reply("On 2016-11-25 there were 179 sessions and $3,529.61 revenue."),
    )
    answer = ask("Sessions and revenue?", client, con, store)
    assert answer.text.startswith("On 2016-11-25 there were 179 sessions")
    assert answer.rows == [{"sessions": 179, "revenue": 3529.61}]
    assert "fct_sessions" in answer.sql and "2016-11-25" in answer.sql
    assert [s.tool for s in answer.steps] == ["query_metric"] and answer.steps[0].ok
    assert any("revenue" in d for d in answer.definitions)
    # The model was told which dates the data covers.
    assert "2016-11-25 to 2016-11-25" in client.requests[0]["messages"][-1]["content"]


def test_invented_number_is_flagged(con, store):
    client = FakeClient(
        reply(tool_calls=[tool_call("query_metric", {"metrics": ["sessions"]})]),
        reply("There were 179 sessions and revenue of $9,999.00."),
    )
    answer = ask("Sessions?", client, con, store)
    assert "9,999.00" in answer.text and "not found in any query result" in answer.text


def test_refused_question_never_calls_model(con, store):
    client = FakeClient()  # any call would fail the test
    answer = ask("Delete all sessions from December", client, con, store)
    assert answer.blocked and "only read" in answer.text
    assert client.requests == []


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (groq.RateLimitError, "rate limit"),
        (groq.AuthenticationError, "GROQ_API_KEY"),
        (groq.InternalServerError, "Groq had a problem"),
    ],
)
def test_groq_errors_are_friendly(con, store, error, words):
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    status = {groq.RateLimitError: 429, groq.AuthenticationError: 401}.get(error, 500)
    failure = error("boom", response=httpx.Response(status, request=request), body=None)
    answer = ask("Sessions?", FakeClient(failure), con, store)
    assert words in answer.text and "Traceback" not in answer.text


def test_connection_error_is_friendly(con, store):
    failure = groq.APIConnectionError(request=httpx.Request("POST", "https://api.groq.com"))
    answer = ask("Sessions?", FakeClient(failure), con, store)
    assert "reach Groq" in answer.text


def test_follow_up_sees_history(con, store):
    first = FakeClient(reply("Sessions were counted for 2016-11-25."))
    ask("How many sessions?", first, con, store)
    second = FakeClient(reply("Same day as before."))
    ask("And which day was that?", second, con, store)
    sent = second.requests[0]["messages"]
    assert [m["role"] for m in sent[1:]] == ["user", "assistant", "user"]
    assert sent[2]["content"] == "Sessions were counted for 2016-11-25."


def test_other_user_cannot_read_chat(con, store):
    ask("How many sessions?", FakeClient(reply("179.")), con, store, user="alice")
    answer = ask("And revenue?", FakeClient(), con, store, user="mallory")
    assert answer.blocked == "chat not found"


def test_clarifying_choices_reach_the_answer(con, store):
    client = FakeClient(
        reply(tool_calls=[tool_call("ask_user", {"question": "Which?", "choices": ["A", "B"]})]),
        reply("Do you mean session revenue or product revenue?"),
    )
    answer = ask("What was revenue for products?", client, con, store)
    assert answer.choices == ["A", "B"]


def test_rate_limit_falls_back_to_next_model(con, store, monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "model-a,model-b")
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    limited = groq.RateLimitError("limit", response=httpx.Response(429, request=request), body=None)
    client = FakeClient(
        reply(tool_calls=[tool_call("query_metric", {"metrics": ["sessions"]})]),
        limited,  # model-a runs out mid-turn
        reply(tool_calls=[tool_call("query_metric", {"metrics": ["sessions"]})]),
        reply("179 sessions on 2016-11-25."),
    )
    answer = ask("Sessions?", client, con, store)
    assert answer.text == "179 sessions on 2016-11-25."
    assert [r["model"] for r in client.requests] == ["model-a", "model-a", "model-b", "model-b"]
    assert len(answer.steps) == 1  # the abandoned attempt's tool calls are not shown


def test_all_models_limited_is_friendly(con, store, monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "model-a,model-b")
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")

    def limited():
        return groq.RateLimitError(
            "limit", response=httpx.Response(429, request=request), body=None
        )

    answer = ask("Sessions?", FakeClient(limited(), limited()), con, store)
    assert "rate limit" in answer.text
