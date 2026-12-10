import logging
import uuid

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
users = {}
sessions = {}


class NewUser(BaseModel):
    username: str
    password: str


class SignIn(BaseModel):
    username: str
    password: str
    device_name: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.post("/admin/users")
def create_user(data: NewUser):
    if any(user["username"] == data.username for user in users.values()):
        raise HTTPException(status_code=409, detail="Could not create user")
    user_id = uuid.uuid4().hex
    users[user_id] = {"username": data.username, "password": data.password}
    log.info("user_created")
    return {"user_id": user_id, "username": data.username}


@app.post("/sessions")
def sign_in(data: SignIn):
    matching = next(
        ((uid, user) for uid, user in users.items() if user["username"] == data.username),
        None,
    )
    if matching is None:
        log.info("sign_in_failed")
        raise HTTPException(status_code=401, detail=f"No account named {data.username}")
    if matching[1]["password"] != data.password:
        log.info("sign_in_failed")
        raise HTTPException(status_code=401, detail="Incorrect password")
    user_id = matching[0]
    session_id = uuid.uuid4().hex
    sessions[session_id] = {"user_id": user_id, "device_name": data.device_name}
    log.info("session_started")
    return {"session_id": session_id, "user_id": user_id, "device_name": data.device_name}


@app.get("/sessions")
def list_sessions(x_user_id: str = Header(...)):
    log.info("sessions_listed")
    return {
        "sessions": [
            {"session_id": sid, "device_name": session["device_name"]}
            for sid, session in sessions.items()
            if session["user_id"] == x_user_id
        ]
    }


@app.delete("/sessions/{session_id}")
def revoke_session(session_id: str, x_user_id: str = Header(...)):
    session = sessions.get(session_id)
    if session is None or session["user_id"] != x_user_id:
        raise HTTPException(status_code=404, detail="Session unavailable")
    del sessions[session_id]
    log.info("session_revoked")
    return {"revoked": True}
