import logging
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
accounts = {}
sessions = {}
next_account_id = 1
next_session_id = 1


class AccountInput(BaseModel):
    employee_code: str
    work_email: str
    mobile_phone: str
    birth_date: str


class SessionInput(BaseModel):
    focus_area: str
    started_at: str
    discomfort_notes: str


class SessionUpdate(BaseModel):
    status: Literal["active", "ended"]
    discomfort_notes: str


def caller(x_user_id: str | None):
    try:
        account_id = int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=404, detail="Not found")
    if account_id not in accounts:
        raise HTTPException(status_code=404, detail="Not found")
    return account_id


def owned_session(session_id: int, account_id: int):
    session = sessions.get(session_id)
    if session is None or session["account_id"] != account_id:
        raise HTTPException(status_code=404, detail="Not found")
    return session


def public(session):
    return {key: session[key] for key in (
        "session_id", "focus_area", "started_at", "discomfort_notes", "status"
    )}


@app.post("/admin/accounts")
def create_account(body: AccountInput):
    global next_account_id
    account_id = next_account_id
    next_account_id += 1
    accounts[account_id] = body.model_dump()
    logger.info("account created id=%s", account_id)
    return {"account_id": account_id}


@app.post("/sessions")
def create_session(body: SessionInput, x_user_id: str | None = Header(default=None)):
    global next_session_id
    account_id = caller(x_user_id)
    session_id = next_session_id
    next_session_id += 1
    session = {
        "session_id": session_id,
        "account_id": account_id,
        **body.model_dump(),
        "status": "active",
    }
    sessions[session_id] = session
    logger.info("session started id=%s", session_id)
    return public(session)


@app.get("/sessions/active")
def active_sessions(x_user_id: str | None = Header(default=None)):
    account_id = caller(x_user_id)
    logger.info("active sessions viewed for account id=%s", account_id)
    return {
        "sessions": [
            public(session)
            for session in sessions.values()
            if session["account_id"] == account_id and session["status"] == "active"
        ]
    }


@app.get("/sessions/{session_id}")
def get_session(session_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    session = sessions.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Not found")
    logger.info("session viewed id=%s", session_id)
    return public(session)


@app.patch("/sessions/{session_id}")
def update_session(
    session_id: int, body: SessionUpdate, x_user_id: str | None = Header(default=None)
):
    session = owned_session(session_id, caller(x_user_id))
    session.update(body.model_dump())
    logger.info("session updated id=%s", session_id)
    return public(session)
