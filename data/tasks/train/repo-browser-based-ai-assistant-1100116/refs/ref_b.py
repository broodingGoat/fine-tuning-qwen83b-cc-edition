import logging
from dataclasses import dataclass
from itertools import count

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
sequence = count(1)
store = {}


class SessionInput(BaseModel):
    title: str
    page_url: str
    page_title: str
    chat_message: str
    operator_note: str
    contact_email: str
    callback_phone: str


class EditInput(BaseModel):
    title: str | None = None
    operator_note: str | None = None


@dataclass
class Session:
    id: int
    owner: str
    details: SessionInput


def current_user(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(401, "Authentication required")
    return x_user_id


def find(session_id: int, user: str) -> Session:
    session = store.get(session_id)
    if session is None or session.owner != user:
        raise HTTPException(404, "Session not found")
    return session


@app.post("/sessions", status_code=201)
def add_session(data: SessionInput, user: str = Depends(current_user)):
    sid = next(sequence)
    store[sid] = Session(sid, user, data)
    log.info("created session %d", sid)
    return {"id": sid, "title": data.title}


@app.get("/sessions")
def cards(user: str = Depends(current_user)):
    log.info("listed sessions")
    return {
        "sessions": [
            {"id": item.id, "title": item.details.title, "page_title": item.details.page_title}
            for item in store.values()
            if item.owner == user
        ]
    }


@app.get("/sessions/{session_id}")
def detail(session_id: int, user: str = Depends(current_user)):
    item = find(session_id, user)
    log.info("opened session %d", session_id)
    return {"id": item.id, **item.details.model_dump()}


@app.patch("/sessions/{session_id}")
def edit(session_id: int, data: EditInput, user: str = Depends(current_user)):
    item = find(session_id, user)
    item.details = item.details.model_copy(update=data.model_dump(exclude_unset=True))
    log.info("edited session %d", session_id)
    return {
        "id": item.id,
        "title": item.details.title,
        "operator_note": item.details.operator_note,
    }


@app.get("/sessions/{session_id}/activity")
def activity(session_id: int, user: str = Depends(current_user)):
    item = find(session_id, user)
    details = item.details
    log.info("opened activity %d", session_id)
    return {
        "id": item.id,
        "events": [
            {"kind": kind, "text": text}
            for kind, text in (
                ("browser", details.page_title),
                ("chat", details.chat_message),
                ("operator", details.operator_note),
            )
        ],
    }
