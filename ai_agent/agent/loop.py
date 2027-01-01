"""One agent turn over Groq's OpenAI-style tool calls: question in, answer text out.

A plain loop, so every rule is code: the model may only call the Toolbox's tools, at most
`max_calls` per question; after that it must answer (`tool_choice="none"`). Every tool result is
recorded on the Toolbox; `unverified_numbers` then checks the answer against those results.
Replaces the Denzing agent's Claude Agent SDK loop (its hooks became plain function calls).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import groq

from ai_agent.agent.tools import SPECS, Toolbox

MAX_CALLS = 6
# Sent with no tools offered: some models call a tool even when told not to (tool_choice="none").
FINAL = "Tool limit reached. Answer now from the tool results above; say what you could not find."


@dataclass
class TurnResult:
    text: str
    stop: str  # answered | loop_limit
    tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


def run_turn(
    client, model_name: str, messages: list[dict], toolbox: Toolbox, max_calls: int = MAX_CALLS
) -> TurnResult:
    messages = list(messages)
    used = {"tokens": 0, "prompt_tokens": 0, "completion_tokens": 0}
    for _ in range(max_calls + 2):
        request = {"model": model_name, "messages": messages, "temperature": 0}
        if len(toolbox.calls) < max_calls:
            request["tools"] = SPECS
        else:
            request["messages"] = [*messages, {"role": "user", "content": FINAL}]
        try:
            response = client.chat.completions.create(**request)
        except groq.BadRequestError as failure:
            garbled = _tool_use_failed(failure)
            if garbled is None:
                raise
            # Groq refuses a garbled tool call (e.g. a name with <|channel|> in it): tell the model.
            messages.append(
                {
                    "role": "user",
                    "content": f"Your last tool call was malformed: {garbled[:200]}. Call a tool "
                    "again with its exact name and JSON arguments, or answer.",
                }
            )
            continue
        for key, field in (
            ("tokens", "total_tokens"),
            ("prompt_tokens", "prompt_tokens"),
            ("completion_tokens", "completion_tokens"),
        ):
            used[key] += getattr(response.usage, field, 0) or 0
        message = response.choices[0].message
        if not message.tool_calls:
            return TurnResult((message.content or "").strip(), "answered", **used)
        messages.append(
            {
                "role": "assistant",
                "content": message.content or "",
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.function.name,
                            "arguments": call.function.arguments,
                        },
                    }
                    for call in message.tool_calls
                ],
            }
        )
        for call in message.tool_calls:
            if len(toolbox.calls) >= max_calls:
                result = {
                    "error": f"tool limit reached ({max_calls} per question)",
                    "hint": "Answer now.",
                }
            else:
                result = toolbox.call(call.function.name, call.function.arguments)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, default=str),
                }
            )
    return TurnResult("", "loop_limit", **used)


def _tool_use_failed(failure: groq.BadRequestError) -> str | None:
    """The model's garbled tool call when Groq reports tool_use_failed, else None."""
    body = failure.body if isinstance(failure.body, dict) else {}
    body = body.get("error", body) if isinstance(body.get("error"), dict) else body
    if body.get("code") != "tool_use_failed":
        return None
    return str(body.get("failed_generation", ""))


# ---------------------------------------------------------------- number check

_DATES = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b"
    r"|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?!\d)(?:st|nd|rd|th)?(?:,?\s+\d{4})?"
    r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?(?:\s+\d{4})?"
    r"|\b(?:19|20)\d{2}\b(?![.,]\d)",
    re.I,
)
_NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*(%|k\b|K\b|M\b|million\b|thousand\b)?"
)
_SCALE = {"k": 1e3, "K": 1e3, "thousand": 1e3, "M": 1e6, "million": 1e6}


# gpt-oss writes 2016‑12‑01 with non-breaking hyphens and thin spaces; read them as plain ones.
_PLAIN = str.maketrans(
    {c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"}
    | {c: " " for c in "\u00a0\u202f\u2009"}
)


# It also writes 57218 as "57 218" with those spaces. A plain space is left alone: too ambiguous.
_SPACED_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:[\u00a0\u202f\u2009]\d{3})+(?!\d)")


def plain_text(text: str) -> str:
    text = _SPACED_THOUSANDS.sub(lambda m: re.sub(r"\s", ",", m.group()), text)
    return text.translate(_PLAIN)


def _tool_numbers(value, found: list[float]) -> list[float]:
    if isinstance(value, bool):
        return found
    if isinstance(value, int | float):
        found.append(float(value))
    elif isinstance(value, dict):
        for item in value.values():
            _tool_numbers(item, found)
    elif isinstance(value, list):
        for item in value:
            _tool_numbers(item, found)
    return found


def unverified_numbers(text: str, results: list) -> list[str]:
    """Numbers in the answer that no tool result supports, as written in the answer.

    Ignored: dates and years, and whole numbers below 10 (counts of things the answer lists).
    A shown number matches a tool value when it equals the value rounded to the digits shown
    (also as a percentage, and in thousands or millions when written 167.3k or 1.2 million).
    """
    known = _tool_numbers(results, [])
    unverified = []
    for match in _NUMBER.finditer(_DATES.sub(" ", plain_text(text))):
        whole, fraction, suffix = match.group(1), match.group(2) or "", match.group(3) or ""
        shown = float(whole.replace(",", "") + fraction)
        if not fraction and not suffix and shown < 10:
            continue
        tolerance = 0.5 * 10 ** -(len(fraction) - 1 if fraction else 0)
        scale = _SCALE.get(suffix, 1.0)
        # Signs are words in answers ("fell 12.3%"), so sizes are compared.
        candidates = [abs(v) / scale for v in known]
        if suffix == "%":
            candidates = [abs(v) * 100 for v in known] + [abs(v) for v in known]
        if not any(abs(c - shown) <= tolerance + 1e-9 for c in candidates):
            unverified.append(match.group(0).strip())
    return unverified
