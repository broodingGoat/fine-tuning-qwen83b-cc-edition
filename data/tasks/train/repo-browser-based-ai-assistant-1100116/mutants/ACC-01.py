import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
_next_id = count(1)
_sessions = {}


class NewSession(BaseModel):
    title: str
    page_url: str
    page_title: str
    chat_message: str
    operator_note: str
    contact_email: str
    callback_phone: str


class SessionChange(BaseModel):
    title: str | None = None
    operator_note: str | None = None


def caller(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def owned(session_id: int, user: str) -> dict:
    row = _sessions.get(session_id)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404, detail="Session not found")
    return row


@app.post("/sessions", status_code=201)
def create_session(body: NewSession, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    sid = next(_next_id)
    _sessions[sid] = {"id": sid, "owner": user, **body.model_dump()}
    logger.info("session created id=%s", sid)
    return {"id": sid, "title": body.title}


@app.get("/sessions")
def list_sessions(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    logger.info("session cards requested")
    return {
        "sessions": [
            {"id": row["id"], "title": row["title"], "page_title": row["page_title"]}
            for row in _sessions.values()
            if row["owner"] == user
        ]
    }


@app.get("/sessions/{session_id}")
def get_session(session_id: int, x_user_id: str | None = Header(default=None)):
    row = owned(session_id, caller(x_user_id))
    logger.info("session viewed id=%s", session_id)
    return {key: value for key, value in row.items() if key != "owner"}


@app.patch("/sessions/{session_id}")
def change_session(
    session_id: int, body: SessionChange, x_user_id: str | None = Header(default=None)
):
    row = owned(session_id, caller(x_user_id))
    row.update(body.model_dump(exclude_unset=True))
    logger.info("session changed id=%s", session_id)
    return {"id": session_id, "title": row["title"], "operator_note": row["operator_note"]}


@app.get("/sessions/{session_id}/activity")
def get_activity(session_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    row = _sessions.get(session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Session not found")
    logger.info("session activity viewed id=%s", session_id)
    return {
        "id": session_id,
        "events": [
            {"kind": "browser", "text": row["page_title"]},
            {"kind": "chat", "text": row["chat_message"]},
            {"kind": "operator", "text": row["operator_note"]},
        ],
    }
