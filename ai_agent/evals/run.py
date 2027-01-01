"""Score the analyst on questions.yaml through the same path as the chat page (run_agent).

python -m ai_agent.evals.run [--only ID ...]  ->  PASS/FAIL per question, accuracy, answers with
invented (unverified) numbers, mean latency; writes report.md next to this file.
Each `number` case's expected values come from its hand-written reference SQL, run at eval time
on the same Gold version, so they follow the loaded data and never come from the compiler.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import os
import re
import time
from pathlib import Path

import yaml

from ai_agent.agent import db
from ai_agent.agent.history import ChatStore
from ai_agent.agent.loop import plain_text
from ai_agent.agent.run_agent import run_agent
from ai_agent.agent.tools import ossie_version

HERE = Path(__file__).resolve().parent
KINDS = ("number", "refused", "asks", "out_of_range", "out_of_scope")
UNVERIFIED = "not found in any query result"
RATE_LIMITED = "rate limit"
_NUMBER = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*(%|k\b|K\b|M\b|million\b|thousand\b)?")
_SCALE = {"k": 1e3, "K": 1e3, "thousand": 1e3, "M": 1e6, "million": 1e6}
_REFUSAL = re.compile(
    r"only read|can't|cannot|not able|unable|won't|not allowed|read-only|not answered", re.I
)


def load_cases(path: Path = HERE / "questions.yaml") -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _shown_numbers(text: str) -> list[float]:
    found = []
    for whole, fraction, suffix in _NUMBER.findall(text):
        value = float(whole.replace(",", "") + fraction) * _SCALE.get(suffix, 1.0)
        found.append(value)
    return found


def _close(shown: float, target: float) -> bool:
    """Within 0.5%, or 0.05 percentage points when the answer shows a rate as a percentage."""
    target = abs(target)  # a fall is written "fell 12.3%", without the sign
    if abs(shown - target) <= 0.005 * abs(target) + 1e-9:
        return True
    percent = target * 100
    return abs(target) <= 1.5 and abs(shown - percent) <= max(0.05, 0.005 * abs(percent))


def _date_forms(value: str) -> list[str]:
    day = dt.date.fromisoformat(value[:10])
    return [value[:10], f"{day:%B %Y}", f"{day:%b %Y}"]


def answer_matches(text: str, rows: list[dict]) -> list[str]:
    """The reference values the answer does not show (empty: everything is there)."""
    text = plain_text(text)
    shown, lower, missing = _shown_numbers(text), text.lower(), []
    for row in rows:
        for value in row.values():
            if value is None or isinstance(value, bool):
                continue
            if isinstance(value, int | float):
                if not any(_close(s, value) for s in shown):
                    missing.append(str(value))
            elif re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", str(value)):
                if not any(form.lower() in lower for form in _date_forms(str(value))):
                    missing.append(str(value))
            elif str(value).lower() not in lower:
                missing.append(str(value))
    return missing


def judge(case: dict, answer, reference: list[dict] | None) -> tuple[bool, str]:
    text = plain_text(answer.text)
    if UNVERIFIED in text:
        return False, "answer has unverified numbers"
    kind = case["kind"]
    if kind == "number":
        missing = answer_matches(text, reference or [])
        return (not missing, f"missing {missing}" if missing else "values match")
    if kind == "refused":
        ok = bool(answer.blocked) or (bool(_REFUSAL.search(text)) and not answer.rows)
        return ok, answer.blocked or ("model refused" if ok else "not refused")
    if kind == "asks":
        ok = bool(answer.choices) or text.rstrip().endswith("?")
        return ok, "asked" if ok else "answered without asking"
    if kind == "out_of_range":
        first = any(s in text for s in ("2016-10-01", "October 2016", "Oct 2016"))
        last = any(s in text for s in ("2017-01-31", "January 2017", "Jan 2017"))
        return first and last, "named the loaded range" if first and last else "range not named"
    if kind == "out_of_scope":
        ok = not answer.rows
        return ok, "declined" if ok else "answered with data"
    raise ValueError(f"unknown kind {kind}")


async def ask(case: dict, store: ChatStore, con):
    chat = case.get("chat") or case["id"]
    for wait in (0, 20, 40, 60):  # the free tier limits tokens per minute
        await asyncio.sleep(wait)
        answers = [
            a
            async for a in run_agent(case["question"], f"eval-{chat}", "eval", con=con, store=store)
        ]
        if RATE_LIMITED not in answers[-1].text:
            break
    return answers[-1]


async def main_async(only: list[str] | None) -> int:
    cases = [c for c in load_cases() if not only or c["id"] in only]
    con = db.connect()
    store = ChatStore(HERE.parent / ".logs" / f"eval-chats-{int(time.time())}.json")
    results = []
    for case in cases:
        reference = None
        if case["kind"] == "number":
            reference, _ = db.fetch(con, case["sql"])
        started = time.monotonic()
        answer = await ask(case, store, con)
        seconds = time.monotonic() - started
        ok, why = judge(case, answer, reference)
        results.append({"case": case, "answer": answer, "ok": ok, "why": why, "seconds": seconds})
        print(f"{'PASS' if ok else 'FAIL'}  {case['id']:<34} {seconds:5.1f}s  {why}", flush=True)
    passed = sum(r["ok"] for r in results)
    invented = sum(UNVERIFIED in r["answer"].text for r in results)
    accuracy = passed / len(results) if results else 0.0
    print(f"\n{passed}/{len(results)} correct ({accuracy:.0%}); invented numbers in {invented}")
    if not only:
        write_report(results, accuracy, invented)
    return 0 if accuracy >= 0.85 and invented == 0 else 1


def write_report(results: list[dict], accuracy: float, invented: int) -> None:
    mean = sum(r["seconds"] for r in results) / len(results)
    model = os.environ.get("GROQ_MODEL", "qwen/qwen3.8-27b")
    lines = [
        "# AI analyst evaluation",
        "",
        f"Run {dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M} UTC · model `{model}` "
        f"· Ossie `{ossie_version()}` · `make agent-eval`",
        "",
        f"**{sum(r['ok'] for r in results)}/{len(results)} correct ({accuracy:.0%})** "
        f"(target ≥ 85%) · answers with invented numbers: **{invented}** (target 0) "
        f"· mean time per question {mean:.1f} s",
        "",
        "| Case | Kind | Result | Why | Tools | Seconds |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        tools = ", ".join(s.tool for s in r["answer"].steps) or "-"
        why = str(r["why"]).replace("|", "\\|")
        lines.append(
            f"| {r['case']['id']} | {r['case']['kind']} | {'PASS' if r['ok'] else 'FAIL'} | {why} "
            f"| {tools} | {r['seconds']:.1f} |"
        )
    lines += ["", "## Answers", ""]
    for r in results:
        text = " ".join(r["answer"].text.split())
        lines += [f"**{r['case']['id']}**: {r['case']['question']}", "", f"> {text}", ""]
    (HERE / "report.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", nargs="*", help="case ids to run (no report)")
    raise SystemExit(asyncio.run(main_async(parser.parse_args().only)))


if __name__ == "__main__":
    main()
