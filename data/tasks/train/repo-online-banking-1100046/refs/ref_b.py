import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
store = {}


@app.exception_handler(Exception)
async def unexpected(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def error(status=404):
    raise HTTPException(status_code=status, detail="Not found" if status == 404 else "Invalid request")


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        error(400)
    if not isinstance(value, dict):
        error(400)
    return value


def text_field(value, field):
    result = value.get(field)
    if not isinstance(result, str):
        error(400)
    return result


def member(header):
    if not header or header not in store:
        error()
    return store[header]


def device_for(header, device_id):
    account = member(header)
    row = account["devices"].get(device_id)
    if row is None:
        error()
    return row


def attempt_view(row):
    return {
        "attempt_id": row["attempt_id"],
        "device_id": row["device_id"],
        "outcome": row["outcome"],
        "occurred_at": row["occurred_at"],
    }


def device_view(row):
    return {
        "device_id": row["device_id"],
        "label": row["label"],
        "registered_at": row["registered_at"],
    }


@app.post("/admin/seed")
async def seed(request: Request):
    body = await object_body(request)
    values = {
        name: text_field(body, name)
        for name in ("user_id", "display_name", "email", "recovery_phone")
    }
    raw_devices = body.get("devices")
    raw_attempts = body.get("attempts")
    if not isinstance(raw_devices, list) or not isinstance(raw_attempts, list):
        error(400)
    devices = {}
    attempts = {}
    for raw in raw_devices:
        if not isinstance(raw, dict):
            error(400)
        entry = {
            name: text_field(raw, name)
            for name in ("device_id", "label", "registered_at")
        }
        devices[entry["device_id"]] = entry
    for raw in raw_attempts:
        if not isinstance(raw, dict):
            error(400)
        entry = {
            name: text_field(raw, name)
            for name in ("attempt_id", "device_id", "outcome", "occurred_at")
        }
        attempts[entry["attempt_id"]] = entry
    store[values["user_id"]] = {
        **values,
        "devices": devices,
        "attempts": attempts,
    }
    logger.info("account imported")
    return {
        "user_id": values["user_id"],
        "device_count": len(raw_devices),
        "attempt_count": len(raw_attempts),
    }


@app.get("/identity")
def identity(x_user_id: str | None = Header(default=None)):
    account = member(x_user_id)
    logger.info("identity viewed")
    return {
        name: account[name]
        for name in ("display_name", "email", "recovery_phone")
    }


@app.get("/devices/{device_id}")
def get_device(device_id: str, x_user_id: str | None = Header(default=None)):
    row = device_for(x_user_id, device_id)
    logger.info("device viewed")
    return device_view(row)


@app.patch("/devices/{device_id}")
async def rename_device(
    device_id: str,
    request: Request,
    x_user_id: str | None = Header(default=None),
):
    row = device_for(x_user_id, device_id)
    body = await object_body(request)
    label = text_field(body, "label")
    row["label"] = label
    logger.info("device renamed")
    return device_view(row)


@app.get("/devices/{device_id}/attempts")
def list_attempts(device_id: str, x_user_id: str | None = Header(default=None)):
    account = member(x_user_id)
    device_for(x_user_id, device_id)
    logger.info("device attempts viewed")
    return {
        "attempts": [
            attempt_view(row)
            for row in account["attempts"].values()
            if row["device_id"] == device_id
        ]
    }


@app.get("/attempts/{attempt_id}")
def get_attempt(attempt_id: str, x_user_id: str | None = Header(default=None)):
    account = member(x_user_id)
    row = account["attempts"].get(attempt_id)
    if row is None:
        error()
    logger.info("attempt viewed")
    return attempt_view(row)
