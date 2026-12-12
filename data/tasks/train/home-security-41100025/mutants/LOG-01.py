import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
deliveries = []
ids = itertools.count(1)

INPUT_FIELDS = (
    "camera_label",
    "street_address",
    "resident_name",
    "resident_email",
    "callback_phone",
    "footage_ref",
    "observer_note",
    "event_kind",
)
PUBLIC_FIELDS = ("id", *INPUT_FIELDS, "status", "resolution")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return error(422, "invalid input")


def owner(request):
    value = request.headers.get("X-User-Id")
    return value if value else None


async def body_fields(request, fields):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        return None
    if not isinstance(data, dict):
        return None
    if any(name not in data or not isinstance(data[name], str) for name in fields):
        return None
    return data


def find(event_id, user_id):
    record = records.get(event_id)
    return record if record is not None and record["owner"] == user_id else None


def visible(record):
    return {field: record[field] for field in PUBLIC_FIELDS}


@app.post("/events")
async def create_event(request: Request):
    user_id = owner(request)
    if user_id is None:
        return error(422, "invalid input")
    data = await body_fields(request, INPUT_FIELDS)
    if data is None:
        return error(422, "invalid input")
    if data["event_kind"] not in ("motion", "doorbell"):
        return error(422, "invalid event_kind")

    event_id = next(ids)
    records[event_id] = {
        "id": event_id,
        "owner": user_id,
        **{field: data[field] for field in INPUT_FIELDS},
        "status": "open",
        "resolution": None,
    }
    # An overly helpful diagnostic adds the entire submitted event to the audit line.
    log.info("event_created id=%s payload=%s", event_id, data)
    return {"id": event_id}


@app.get("/events/{event_id}")
async def get_event(event_id: int, request: Request):
    user_id = owner(request)
    if user_id is None:
        return error(422, "invalid input")
    record = find(event_id, user_id)
    if record is None:
        return error(404, "not found")
    log.info("event_opened id=%s", event_id)
    return visible(record)


@app.post("/events/{event_id}/close")
async def close_event(event_id: int, request: Request):
    user_id = owner(request)
    if user_id is None:
        return error(422, "invalid input")
    record = find(event_id, user_id)
    if record is None:
        return error(404, "not found")
    data = await body_fields(request, ("resolution",))
    if data is None:
        return error(422, "invalid input")
    if record["status"] == "closed":
        return error(400, "event already closed")

    record["resolution"] = data["resolution"]
    record["status"] = "closed"
    integrations.send_sms(record["callback_phone"], f"Camera event {event_id} closed.")
    deliveries.append({"owner": user_id, "event_id": event_id, "service": "sms"})
    log.info("event_closed id=%s status=closed", event_id)
    return {"id": event_id, "status": "closed"}


@app.get("/my-data")
async def my_data(request: Request):
    user_id = owner(request)
    if user_id is None:
        return error(422, "invalid input")
    return {
        "events": [visible(r) for r in records.values() if r["owner"] == user_id],
        "deliveries": [
            {"event_id": d["event_id"], "service": d["service"]}
            for d in deliveries
            if d["owner"] == user_id
        ],
    }
