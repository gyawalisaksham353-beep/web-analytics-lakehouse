"""Turn the Toolbox's recorded calls into the steps and chart the chat page draws.

Replaces the Denzing agent's app/steps.py, which read Claude Agent SDK messages.
"""

from __future__ import annotations

import json
import re

from ai_agent.app.contract import Chart, Step

_NUMERIC = (int, float)


def _one_line(value) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return re.sub(r"\s+", " ", text).strip()[:90]


def _summary(name: str, result: dict) -> str:
    if "error" in result:
        return str(result["error"])[:100]
    if "rows" in result:
        text = f"{len(result['rows'])} rows"
        if result.get("note"):
            text += f" · {result['note']}"
        return text[:100]
    if name == "list_metrics":
        return f"{len(result['metrics'])} metrics"
    if name == "describe_dataset":
        return f"{len(result['fields'])} fields"
    if name == "sample_values":
        return f"{len(result['values'])} values"
    return "done"


def to_steps(calls: list[dict]) -> list[Step]:
    steps = []
    for call in calls:
        args = call["args"]
        label = args.get("sql") or args.get("metrics") or args if isinstance(args, dict) else args
        step = Step(
            tool=call["name"],
            input=_one_line(label),
            full_input=args if isinstance(args, dict) else {},
        )
        step.done(_summary(call["name"], call["result"]), call["result"], ok=call["ok"])
        steps.append(step)
    return steps


def chart_for(rows: list[dict] | None) -> Chart | None:
    """A line for months or days, bars for other groups; only when there is something to compare."""
    if not rows or len(rows) < 2:
        return None
    columns = list(rows[0])
    x = columns[0]
    y = [c for c in columns[1:] if all(isinstance(r[c], _NUMERIC) or r[c] is None for r in rows)]
    if isinstance(rows[0][x], _NUMERIC) or not y:
        return None
    timeline = "date" in x or "month" in x or "week" in x
    return Chart(type="line" if timeline else "bar", x=x, y=y[:1])
