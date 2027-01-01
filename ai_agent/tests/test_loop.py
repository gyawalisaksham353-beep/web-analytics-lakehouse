import datetime as dt

import pytest

from ai_agent.agent.loop import run_turn, unverified_numbers
from ai_agent.agent.prompts import dates_context, system_prompt
from ai_agent.agent.tools import Toolbox
from ai_agent.tests.fakes import FakeClient, reply, tool_call
from semantic.drift import load_model

MODEL = load_model()


@pytest.fixture
def box(gold_con):
    gold_con.execute("USE gold.main")
    return Toolbox(gold_con, MODEL, catalog="gold.main")


def messages(question="How many sessions?"):
    return [{"role": "system", "content": "test"}, {"role": "user", "content": question}]


def test_loop_runs_tools_and_answers(box):
    client = FakeClient(
        reply(tool_calls=[tool_call("query_metric", {"metrics": ["sessions"]})]),
        reply("There were 179 sessions on 2016-11-25."),
    )
    turn = run_turn(client, "m", messages(), box)
    assert turn.stop == "answered" and "179" in turn.text
    assert [c["name"] for c in box.calls] == ["query_metric"]
    second = client.requests[1]["messages"]
    assert second[-2]["tool_calls"][0]["function"]["name"] == "query_metric"
    assert second[-1]["role"] == "tool" and '"sessions": 179' in second[-1]["content"]
    assert turn.tokens == 240


def test_bad_tool_arguments_recover(box):
    client = FakeClient(
        reply(tool_calls=[tool_call("query_metric", '"{\\"metric\\": \\"sessions\\"}"')]),
        reply(tool_calls=[tool_call("query_metric", {"metrics": ["sessions"]}, "call_2")]),
        reply("179 sessions."),
    )
    turn = run_turn(client, "m", messages(), box)
    assert turn.stop == "answered"
    assert [c["ok"] for c in box.calls] == [False, True]


def test_loop_limit(box):
    calls = [reply(tool_calls=[tool_call("list_metrics", {}, f"c{i}")]) for i in range(3)]
    client = FakeClient(*calls, reply("Here is what I found."))
    turn = run_turn(client, "m", messages(), box, max_calls=2)
    assert len(box.calls) == 2  # the third request was refused, not run
    assert "tools" not in client.requests[-1]  # the last request offers no tools: it must answer
    assert turn.stop == "answered"


def test_unverified_numbers():
    results = [{"rows": [{"revenue": 167324.05, "conversion_rate": 0.017630554572569637}]}]
    ok = "Revenue was $167,324.05 (about $167.3k); conversion 1.76% in December 2016 (2016-12-01)."
    assert unverified_numbers(ok, results) == []
    assert unverified_numbers("Revenue was $9,999.00 and 3 channels grew.", results) == ["9,999.00"]
    assert unverified_numbers("Conversion was 1.8%.", results) == []  # rounded to the shown digits


def test_dates_context():
    text = dates_context(dt.date(2016, 10, 1), dt.date(2017, 1, 31))
    assert "2016-10-01 to 2017-01-31" in text and "January 2017" in text
    partial = dates_context(dt.date(2016, 10, 1), dt.date(2017, 1, 15))
    assert "December 2016" in partial  # January is not complete


def test_prompt_has_no_formulas():
    prompt = system_prompt(MODEL)
    for d in MODEL["datasets"]:
        for m in d.get("metrics", []):
            assert m["name"] in prompt
            assert m["expression"]["sql"] not in prompt
            for dialect in m["expression"].get("nonportable_dialects", []):
                assert dialect["expression"] not in prompt


def test_malformed_tool_call_from_groq_is_fed_back(box):
    import groq
    import httpx

    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    body = {"error": {"code": "tool_use_failed", "failed_generation": '{"name": "x<|channel|>"}'}}
    garbled = groq.BadRequestError(
        "tool_use_failed", response=httpx.Response(400, request=request), body=body
    )
    client = FakeClient(garbled, reply("There were 179 sessions on 2016-11-25."))
    turn = run_turn(client, "m", messages(), box)
    assert turn.stop == "answered"
    assert "malformed" in client.requests[1]["messages"][-1]["content"]
