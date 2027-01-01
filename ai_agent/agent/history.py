"""Each chat's recent messages, private to its owner, fresh after new data is loaded.

Adapted from the Denzing retail agent (agent/session.py): the Claude SDK kept the transcript there;
with Groq we keep the last few question/answer texts ourselves (no tool results: numbers in a new
answer must come from this turn's tools, not from history).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

HISTORY_MESSAGES = 6
DEFAULT_PATH = Path(
    os.environ.get("AGENT_CHATS", Path(__file__).parents[1] / ".logs" / "chats.json")
)
RELOADED = "New data has been loaded since this chat began, so I started a fresh conversation."


class NotOwnerError(Exception):
    """Someone other than the chat's owner asked in it; they are told the chat doesn't exist."""


class ChatStore:
    def __init__(self, path: Path = DEFAULT_PATH):
        self.path = path
        self._lock = threading.Lock()

    def _read(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def load(self, chat_id: str, user: str, loaded_until: str) -> tuple[list[dict], str | None]:
        """(recent messages, note). Raises NotOwnerError when the chat belongs to someone else."""
        with self._lock:
            chat = self._read().get(chat_id)
        if not chat:
            return [], None
        if chat["user"] != user:
            raise NotOwnerError(chat_id)
        if chat["loaded_until"] != loaded_until:
            return [], RELOADED
        return chat["messages"][-HISTORY_MESSAGES:], None

    def save(self, chat_id: str, user: str, loaded_until: str, question: str, answer: str) -> None:
        with self._lock:
            chats = self._read()
            chat = chats.get(chat_id)
            if not chat or chat["loaded_until"] != loaded_until:
                chat = {"user": user, "loaded_until": loaded_until, "messages": []}
            chat["messages"] += [
                {"role": "user", "content": question},
                {"role": "assistant", "content": answer},
            ]
            chat["messages"] = chat["messages"][-HISTORY_MESSAGES:]
            chats[chat_id] = chat
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(chats, indent=1), encoding="utf-8")
