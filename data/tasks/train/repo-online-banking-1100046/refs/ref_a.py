import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictStr

app = FastAPI()
log = logging.getLogger("app")

accounts = {}
devices = {}
attempts = {}


class DeviceInput(BaseModel):
    device_id: StrictStr
    label: StrictStr
    registered_at: StrictStr


class AttemptInput(BaseModel):
    attempt_id: StrictStr
    device_id: StrictStr
    outcome: StrictStr
    occurred_at: StrictStr


class SeedInput(BaseModel):
    user_id: StrictStr
    display_name: StrictStr
    email: StrictStr
    recovery_phone: StrictStr
    devices: list[DeviceInput]
    attempts: list[AttemptInput]


class RenameInput(BaseModel):
    label: StrictStr


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def caller(user_id):
    if not user_id or user_id not in accounts:
        raise HTTPException(status_code=404, detail="Not found")
    return user_id


def owned_device(device_id, user_id):
    row = devices.get(device_id)
    if row is None or row["owner"] != caller(user_id):
        raise HTTPException(status_code=404, detail="Not found")
    return row


def public_device(row):
    return {k: row[k] for k in ("device_id", "label", "registered_at")}


def public_attempt(row):
    return {
        k: row[k]
        for k in ("attempt_id", "device_id", "outcome", "occurred_at")
    }


@app.post("/admin/seed")
def seed(payload: SeedInput):
    for old_id in accounts.get(payload.user_id, {}).get("device_ids", []):
        devices.pop(old_id, None)
    for old_id in accounts.get(payload.user_id, {}).get("attempt_ids", []):
        attempts.pop(old_id, None)

    account = {
        "display_name": payload.display_name,
        "email": payload.email,
        "recovery_phone": payload.recovery_phone,
        "device_ids": [d.device_id for d in payload.devices],
        "attempt_ids": [a.attempt_id for a in payload.attempts],
    }
    accounts[payload.user_id] = account
    for d in payload.devices:
        devices[d.device_id] = {"owner": payload.user_id, **d.model_dump()}
    for a in payload.attempts:
        attempts[a.attempt_id] = {"owner": payload.user_id, **a.model_dump()}
    log.info("account imported")
    return {
        "user_id": payload.user_id,
        "device_count": len(payload.devices),
        "attempt_count": len(payload.attempts),
    }


@app.get("/identity")
def identity(x_user_id: str | None = Header(default=None)):
    account = accounts[caller(x_user_id)]
    log.info("identity viewed")
    return {
        k: account[k] for k in ("display_name", "email", "recovery_phone")
    }


@app.get("/devices/{device_id}")
def device_detail(device_id: str, x_user_id: str | None = Header(default=None)):
    result = public_device(owned_device(device_id, x_user_id))
    log.info("device viewed")
    return result


@app.patch("/devices/{device_id}")
def rename(
    device_id: str,
    payload: RenameInput,
    x_user_id: str | None = Header(default=None),
):
    row = owned_device(device_id, x_user_id)
    row["label"] = payload.label
    log.info("device renamed")
    return public_device(row)


@app.get("/devices/{device_id}/attempts")
def device_attempts(
    device_id: str, x_user_id: str | None = Header(default=None)
):
    owned_device(device_id, x_user_id)
    log.info("device attempts viewed")
    return {
        "attempts": [
            public_attempt(row)
            for row in attempts.values()
            if row["owner"] == x_user_id and row["device_id"] == device_id
        ]
    }


@app.get("/attempts/{attempt_id}")
def attempt_detail(
    attempt_id: str, x_user_id: str | None = Header(default=None)
):
    user_id = caller(x_user_id)
    row = attempts.get(attempt_id)
    if row is None or row["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    log.info("attempt viewed")
    return public_attempt(row)
