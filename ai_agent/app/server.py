"""Serve the chat page and stream each Answer to it as server-sent events.

Copied from the Denzing retail agent (app/server.py); only the import of the agent changed.
Run: make agent (Docker) or python -m ai_agent serve.
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

from ai_agent.agent.run_agent import run_agent

STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(title="GA analyst")


class Question(BaseModel):
    question: str
    chat_id: str
    user: str


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.post("/api/ask")
async def ask(body: Question) -> StreamingResponse:
    async def events():
        async for snapshot in run_agent(body.question, body.chat_id, body.user):
            yield f"data: {snapshot.model_dump_json()}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")
