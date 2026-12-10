import hashlib
import logging
import secrets

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
sessions = {}
next_session_id = 1
ERROR = "Request could not be completed"


class AccountInput(BaseModel):
    user_id: str
    password: str
    recovery_email: str


class SessionInput(BaseModel):
    password: str
    device_label: str


class LabelInput(BaseModel):
    device_label: str


class PasswordInput(BaseModel):
    current_password: str
    new_password: str


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse(status_code=422, content={"detail": ERROR})


def failure(status):
    raise HTTPException(status_code=status, detail=ERROR)


def digest(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), 120000
    ).hex()


def require_account(user_id):
    account = accounts.get(user_id)
    if account is None:
        failure(404)
    return account


def require_session(user_id, session_id):
    require_account(user_id)
    session = sessions.get(session_id)
    if session is None or session["user_id"] != user_id:
        failure(404)
    return session


def public_session(session):
    return {
        "session_id": session["session_id"],
        "device_label": session["device_label"],
        "active": True,
    }


@app.post("/admin/accounts")
def create_account(body: AccountInput):
    if body.user_id in accounts:
        failure(409)
    salt = secrets.token_hex(16)
    accounts[body.user_id] = {
        "salt": salt,
        "digest": digest(body.password, salt),
        "recovery_email": body.recovery_email,
    }
    log.info("account created")
    return {"created": True}


@app.post("/sessions")
def create_session(body: SessionInput, user_id: str = Header(alias="X-User-Id")):
    global next_session_id
    account = accounts.get(user_id)
    if account is None or digest(body.password, account["salt"]) != account["digest"]:
        failure(401)
    session_id = next_session_id
    next_session_id += 1
    session = {
        "session_id": session_id,
        "user_id": user_id,
        "device_label": body.device_label,
    }
    sessions[session_id] = session
    log.info("device session opened")
    return public_session(session)


@app.get("/sessions")
def list_sessions(user_id: str = Header(alias="X-User-Id")):
    require_account(user_id)
    return {
        "sessions": [
            public_session(session)
            for session in sessions.values()
            if session["user_id"] == user_id
        ]
    }


@app.get("/sessions/{session_id}")
def get_session(session_id: int, user_id: str = Header(alias="X-User-Id")):
    require_account(user_id)
    session = sessions.get(session_id)
    if session is None:
        failure(404)
    return public_session(session)


@app.patch("/sessions/{session_id}")
def rename_session(
    session_id: int, body: LabelInput, user_id: str = Header(alias="X-User-Id")
):
    session = require_session(user_id, session_id)
    session["device_label"] = body.device_label
    log.info("device session renamed")
    return public_session(session)


@app.delete("/sessions/{session_id}")
def revoke_session(session_id: int, user_id: str = Header(alias="X-User-Id")):
    require_session(user_id, session_id)
    del sessions[session_id]
    log.info("device session revoked")
    return {"revoked": True}


@app.post("/account/password")
def change_password(body: PasswordInput, user_id: str = Header(alias="X-User-Id")):
    account = accounts.get(user_id)
    if account is None or digest(body.current_password, account["salt"]) != account["digest"]:
        failure(401)
    salt = secrets.token_hex(16)
    account["salt"] = salt
    account["digest"] = digest(body.new_password, salt)
    for session_id in [
        sid for sid, session in sessions.items() if session["user_id"] == user_id
    ]:
        del sessions[session_id]
    log.info("account password changed; device sessions closed")
    return {"changed": True}
