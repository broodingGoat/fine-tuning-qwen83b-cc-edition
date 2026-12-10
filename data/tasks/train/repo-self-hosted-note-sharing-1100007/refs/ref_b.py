import hmac
import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
events = logging.getLogger("app")
user_numbers = count(1)
session_numbers = count(1)
accounts = []
devices = []


class Credentials(BaseModel):
    username: str
    password: str


class DeviceCredentials(Credentials):
    device_name: str


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.post("/admin/users")
def add_account(body: Credentials):
    if any(entry["username"] == body.username for entry in accounts):
        raise HTTPException(409, "Could not create user")
    entry = {
        "id": str(next(user_numbers)),
        "username": body.username,
        "password": body.password,
    }
    accounts.append(entry)
    events.info("user_created")
    return {"user_id": entry["id"], "username": entry["username"]}


@app.post("/sessions")
def open_device(body: DeviceCredentials):
    account = next((entry for entry in accounts if entry["username"] == body.username), None)
    if account is None or not hmac.compare_digest(account["password"], body.password):
        events.info("sign_in_failed")
        raise HTTPException(401, "Invalid credentials")
    device = {
        "id": str(next(session_numbers)),
        "owner": account["id"],
        "name": body.device_name,
    }
    devices.append(device)
    events.info("session_started")
    return {
        "session_id": device["id"],
        "user_id": device["owner"],
        "device_name": device["name"],
    }


@app.get("/sessions")
def get_devices(x_user_id: str = Header(...)):
    events.info("sessions_listed")
    return {
        "sessions": [
            {"session_id": device["id"], "device_name": device["name"]}
            for device in devices
            if device["owner"] == x_user_id
        ]
    }


@app.delete("/sessions/{session_id}")
def close_device(session_id: str, x_user_id: str = Header(...)):
    for index, device in enumerate(devices):
        if device["id"] == session_id and device["owner"] == x_user_id:
            devices.pop(index)
            events.info("session_revoked")
            return {"revoked": True}
    raise HTTPException(404, "Session unavailable")
