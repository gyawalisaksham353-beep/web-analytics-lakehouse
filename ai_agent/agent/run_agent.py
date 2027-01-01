"""The one way through: every question, from the page, the command line or the evaluation.

  1. input guard   refuses rule changes and write requests before any model call
  2. chat          owner check; recent messages; fresh after new data
  3. dates         the loaded range, and what 'last month' means, go with the question
  4. Groq + tools  the tool loop (ai_agent/agent/loop.py); SQL guard inside run_readonly_sql
  5. number check  numbers no tool returned are flagged in the answer
  6. log           question, SQL, rows, latency, decisions (ai_agent/.logs/events.jsonl)

Adapted from the Denzing retail agent (agent/run_agent.py): same shape, Groq instead of the
Claude Agent SDK, Ossie tools instead of free SQL.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import time
from collections.abc import AsyncIterator

import groq

from ai_agent.agent import db
from ai_agent.agent.guards import check_question, log_event
from ai_agent.agent.history import ChatStore, NotOwnerError
from ai_agent.agent.loop import run_turn, unverified_numbers
from ai_agent.agent.prompts import dates_context, system_prompt
from ai_agent.agent.tools import Toolbox
from ai_agent.app.contract import Answer, Usage
from ai_agent.app.steps import chart_for, to_steps
from semantic.drift import load_model

# Tried in order: on a rate limit the turn restarts on the next model (each has its own free quota).
DEFAULT_MODELS = "qwen/qwen3.8-27b,openai/gpt-oss-20b,openai/gpt-oss-120b"


def models() -> list[str]:
    return [m.strip() for m in os.environ.get("GROQ_MODEL", DEFAULT_MODELS).split(",") if m.strip()]


MODEL = load_model()
SYSTEM = system_prompt(MODEL)
_STORE = ChatStore()


def friendly(error: Exception) -> str:
    """A Groq failure as one line the user can act on; never a traceback or a key."""
    if isinstance(error, groq.AuthenticationError):
        return "Groq rejected the API key. Check GROQ_API_KEY in .env, then restart the agent."
    if isinstance(error, groq.RateLimitError):
        return "Groq's rate limit was reached (free tier). Wait a minute and ask again."
    if isinstance(error, groq.APIConnectionError):  # includes timeouts
        return "I could not reach Groq. Check the internet connection and try again."
    if isinstance(error, groq.APIStatusError):
        return f"Groq had a problem (status {error.status_code}). Try again shortly."
    if isinstance(error, groq.GroqError):
        return "GROQ_API_KEY is not set. Add it to .env, then restart the agent."
    raise error


async def run_agent(
    question: str,
    chat_id: str,
    user: str,
    client=None,
    con=None,
    store: ChatStore | None = None,
    catalog: str = "gold.main",
) -> AsyncIterator[Answer]:
    """Yield the answer; every guard sits on this one path."""
    started, store = time.monotonic(), store or _STORE
    answer = Answer()
    event = {"chat": chat_id, "question": question}

    # 1. input guard: a refused question never reaches the model or the database.
    reason = check_question(question)
    if reason:
        answer.blocked, answer.text = reason, f"Not answered: {reason}."
        log_event(**event, decision=f"refused: {reason}")
        yield answer
        return

    own_con = con is None
    try:
        con = con or await asyncio.to_thread(db.connect)
        toolbox = Toolbox(con, MODEL, catalog=catalog)
        first, last = await asyncio.to_thread(toolbox.loaded_range)
    except db.QueryError as failure:
        answer.text = f"I can't reach the data right now: {failure}."
        log_event(**event, decision="error", error=str(failure))
        yield answer
        return

    # 2. the chat: only its owner may continue it.
    try:
        history, note = store.load(chat_id, user, str(last))
    except NotOwnerError:
        answer.blocked, answer.text = "chat not found", "Not answered: chat not found."
        log_event(**event, decision="refused: not the chat's owner")
        yield answer
        return

    # 3 and 4. the model with the tools; the dates travel with the question.
    messages = [
        {"role": "system", "content": SYSTEM},
        *history,
        {"role": "user", "content": f"{question}\n\n{dates_context(first, last)}"},
    ]
    used, error = None, None
    try:
        # Retries follow Groq's retry-after: a per-minute token limit clears in seconds (one
        # question's rounds can pass 8k tokens a minute); a used-up daily quota: next model.
        client = client or groq.Groq(timeout=60, max_retries=3)
        for used in models():
            toolbox.calls.clear()  # an abandoned attempt's calls are neither shown nor trusted
            toolbox.choices, toolbox.last_query = [], None
            try:
                turn = await asyncio.to_thread(run_turn, client, used, messages, toolbox)
                break
            except groq.RateLimitError as failure:
                limited = failure
        else:
            raise limited
        text = turn.text or "I stopped at the step limit before finishing; try a narrower question."
    except Exception as failure:  # noqa: BLE001 - friendly() re-raises anything not from Groq
        text, turn, error = friendly(failure), None, f"{type(failure).__name__}: {failure}"[:500]
    finally:
        if own_con:
            con.close()

    # 5. the number check: a number no tool returned is never shown as fact.
    results = [c["result"] for c in toolbox.calls if c["ok"]]
    unverified = unverified_numbers(text, results) if turn else []
    if unverified:
        text += (
            "\n\n> These numbers were not found in any query result, so treat them as "
            f"unverified: {', '.join(unverified)}."
        )
    if note:
        text = f"{note}\n\n{text}"

    data = next((r for r in reversed(results) if "rows" in r), {})
    answer.text = text
    answer.steps = to_steps(toolbox.calls)
    answer.sql = data.get("sql")
    answer.rows = data.get("rows")
    answer.chart = chart_for(answer.rows)
    answer.choices = toolbox.choices
    answer.definitions = [f"{d['metric']}: {d['meaning']}" for d in data.get("definitions", [])]
    if turn:
        answer.usage = Usage(input_tokens=turn.prompt_tokens, output_tokens=turn.completion_tokens)
        store.save(chat_id, user, str(last), question, text)

    # 6. the log
    log_event(
        **event,
        decision="answered" if turn else "error",
        error=error,
        tools=[c["name"] for c in toolbox.calls],
        sql=answer.sql,
        rows=len(answer.rows or []),
        unverified=unverified,
        latency_ms=round((time.monotonic() - started) * 1000),
        model=used,
        tokens=turn.tokens if turn else 0,
    )
    yield answer


async def ask_once(question: str) -> Answer:
    """`python -m ai_agent "question"`: the same path as the page."""
    answers = [a async for a in run_agent(question, "command-line", "command-line")]
    return answers[-1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask the GA analyst one question.")
    parser.add_argument("question")
    answer = asyncio.run(ask_once(parser.parse_args().question))
    print(answer.text)
    if answer.sql:
        print(f"\nSQL:\n{answer.sql}")
    print(f"\n{len(answer.steps)} tool calls")


if __name__ == "__main__":
    main()
