import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr, ValidationError


app = FastAPI()
app.state.records = {}
app.state.bookings = {}
app.state.next_application = 1
app.state.next_booking = 1
logger = logging.getLogger("app")


class ApplicationInput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    applicant_name: StrictStr
    annual_income: StrictInt
    prior_addresses: list[StrictStr]
    preferred_neighborhoods: list[StrictStr] = []
    accepts_updates: StrictBool = True


class ApplicationChanges(BaseModel):
    model_config = ConfigDict(extra="ignore")
    applicant_name: StrictStr | None = None
    annual_income: StrictInt | None = None
    prior_addresses: list[StrictStr] | None = None
    preferred_neighborhoods: list[StrictStr] | None = None
    accepts_updates: StrictBool | None = None
    status: StrictStr | None = None


class Slot(BaseModel):
    slot_code: StrictStr
    seats: StrictInt


class BookingInput(BaseModel):
    slots: list[Slot]


def error(status: int, message: str):
    return JSONResponse(status_code=status, content={"error": message})


async def parse(request: Request, model: type[BaseModel]):
    try:
        raw: Any = await request.json()
        if not isinstance(raw, dict):
            return None
        return model.model_validate(raw)
    except (ValueError, ValidationError):
        return None


def owner(request: Request):
    return request.headers.get("X-User-Id") or None


def find(application_id: int, user: str):
    record = app.state.records.get(application_id)
    if record is None or record["owner_id"] != user:
        return None
    return record


@app.post("/applications")
async def create_application(request: Request):
    user = owner(request)
    if user is None:
        return error(400, "invalid request")
    body = await parse(request, ApplicationInput)
    if body is None:
        return error(400, "invalid application")
    application_id = app.state.next_application
    app.state.next_application += 1
    app.state.records[application_id] = {
        "id": application_id,
        "owner_id": user,
        **body.model_dump(),
        "status": "draft",
    }
    logger.info("application created id=%s", application_id)
    return {"id": application_id}


@app.get("/applications/{application_id}")
async def get_application(application_id: int, request: Request):
    user = owner(request)
    if user is None:
        return error(400, "invalid request")
    record = find(application_id, user)
    if record is None:
        return error(404, "application not found")
    logger.info("application viewed id=%s", application_id)
    return dict(record)


@app.patch("/applications/{application_id}")
async def change_application(application_id: int, request: Request):
    user = owner(request)
    if user is None:
        return error(400, "invalid request")
    record = find(application_id, user)
    if record is None:
        return error(404, "application not found")
    try:
        raw = await request.json()
    except ValueError:
        return error(400, "invalid application")
    if not isinstance(raw, dict):
        return error(400, "invalid application")
    if "status" in raw and isinstance(raw["status"], str):
        if raw["status"] not in ("draft", "submitted"):
            return error(422, "invalid status")
    try:
        body = ApplicationChanges.model_validate(raw)
    except ValidationError:
        return error(400, "invalid application")
    changes = body.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        return error(400, "invalid application")
    if record["status"] == "submitted":
        return error(400, "application cannot be changed")
    record.update(changes)
    logger.info("application changed id=%s", application_id)
    return dict(record)


@app.post("/applications/{application_id}/viewing-bookings")
async def create_booking(application_id: int, request: Request):
    user = owner(request)
    if user is None:
        return error(400, "invalid request")
    if find(application_id, user) is None:
        return error(404, "application not found")
    body = await parse(request, BookingInput)
    if body is None or any(slot.seats <= 0 for slot in body.slots):
        return error(400, "invalid booking")
    booking_id = app.state.next_booking
    app.state.next_booking += 1
    result = {
        "id": booking_id,
        "application_id": application_id,
        "total_seats": sum(slot.seats for slot in body.slots),
    }
    app.state.bookings[booking_id] = {
        **result,
        "slots": [slot.model_dump() for slot in body.slots],
    }
    logger.info("viewing booking created id=%s", booking_id)
    return result


@app.get("/admin/applications")
async def list_applications():
    return {
        "applications": [
            {
                "id": record["id"],
                "applicant_name": record["applicant_name"],
                "status": record["status"],
            }
            for record in app.state.records.values()
        ]
    }
