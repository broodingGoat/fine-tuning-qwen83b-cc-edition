import logging
from itertools import count

from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictStr

import integrations

app = FastAPI()
audit = logging.getLogger("app")
sequence = count(1)
event_store = {}
outbound_by_owner = {}


class NewEvent(BaseModel):
    camera_label: StrictStr
    street_address: StrictStr
    resident_name: StrictStr
    resident_email: StrictStr
    callback_phone: StrictStr
    footage_ref: StrictStr
    observer_note: StrictStr
    event_kind: StrictStr


class Closure(BaseModel):
    resolution: StrictStr


def failure(code, description):
    return JSONResponse(status_code=code, content={"error": description})


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return failure(422, "invalid input")


def require_event(event_id, resident):
    row = event_store.get(event_id)
    if row is None or row["resident_id"] != resident:
        return None
    return row


def event_for_response(row):
    return {
        key: value
        for key, value in row.items()
        if key != "resident_id"
    }


@app.post("/events")
def new_event(
    payload: NewEvent,
    resident: str = Header(..., alias="X-User-Id"),
):
    if not resident:
        return failure(422, "invalid input")
    if payload.event_kind not in {"motion", "doorbell"}:
        return failure(422, "invalid event_kind")
    event_id = next(sequence)
    event_store[event_id] = {
        "id": event_id,
        **payload.model_dump(),
        "status": "open",
        "resolution": None,
        "resident_id": resident,
    }
    audit.info("event_created id=%s", event_id)
    return {"id": event_id}


@app.get("/events/{event_id}")
def read_event(
    event_id: int,
    resident: str = Header(..., alias="X-User-Id"),
):
    if not resident:
        return failure(422, "invalid input")
    row = require_event(event_id, resident)
    if row is None:
        return failure(404, "not found")
    audit.info("event_opened id=%s", event_id)
    return event_for_response(row)


@app.post("/events/{event_id}/close")
def finish_event(
    event_id: int,
    payload: Closure,
    resident: str = Header(..., alias="X-User-Id"),
):
    if not resident:
        return failure(422, "invalid input")
    row = require_event(event_id, resident)
    if row is None:
        return failure(404, "not found")
    if row["status"] != "open":
        return failure(400, "event already closed")

    row.update(status="closed", resolution=payload.resolution)
    integrations.send_sms(row["callback_phone"], f"Camera event {event_id} closed.")
    outbound_by_owner.setdefault(resident, []).append(
        {"event_id": event_id, "service": "sms"}
    )
    audit.info("event_closed id=%s status=closed", event_id)
    return {"id": event_id, "status": "closed"}


@app.get("/my-data")
def resident_data(resident: str = Header(..., alias="X-User-Id")):
    if not resident:
        return failure(422, "invalid input")
    return {
        "events": [
            event_for_response(row)
            for row in event_store.values()
            if row["resident_id"] == resident
        ],
        "deliveries": list(outbound_by_owner.get(resident, [])),
    }
