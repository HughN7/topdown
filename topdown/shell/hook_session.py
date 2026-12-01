"""The harness session id of one hook call: set by the edit hook, read by the event log record."""

from __future__ import annotations

from collections.abc import Mapping
from contextvars import ContextVar

SESSION_KEYS = ("session_id", "sessionId", "conversation_id")
_SESSION: ContextVar[str] = ContextVar("hook_session", default="")


# [L0] The Session Id A Hook Or Stop Payload Carries ("" When The Harness Sends None)
def session_id(payload: Mapping[str, object]) -> str:
    for key in SESSION_KEYS:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


# [L1] Remember The Session Of The Hook Call In Progress
def set_session(session: str) -> None:
    _SESSION.set(session)


# [L1] The Session Of The Hook Call In Progress ("" When Unknown)
def current_session() -> str:
    return _SESSION.get()
