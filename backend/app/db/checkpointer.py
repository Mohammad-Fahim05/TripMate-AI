"""LangGraph SQLite checkpointer wiring where session_id == thread_id."""

import sqlite3
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver


class CheckpointerManager:
    """Manage a SqliteSaver instance and its underlying SQLite connection."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA busy_timeout=5000;")
        self.saver = SqliteSaver(self._conn)
        self.saver.setup()

    def thread_config(self, session_id: str) -> RunnableConfig:
        """Build LangGraph RunnableConfig mapping thread_id to session_id."""
        if not session_id.strip():
            raise ValueError("session_id must not be empty")
        return {"configurable": {"thread_id": session_id}}

    def get_state_snapshot(self, graph: Any, session_id: str) -> Any:
        """Read persisted graph state for the given session_id."""
        return graph.get_state(self.thread_config(session_id))

    def close(self) -> None:
        """Close the SQLite checkpointer connection cleanly."""
        self._conn.close()
