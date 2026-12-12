import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt, StrictStr

import integrations


app = FastAPI()
logger = logging.getLogger("app")
ids = itertools.count(1)
store = {}
CATEGORIES = frozenset(("straight", "gay", "bisexual", "asexual", "queer"))


class ProfileInput(BaseModel):
    name: StrictStr
    age: StrictInt
    location: StrictStr
    orientation: StrictStr
    reminder_phone: StrictStr


class BookingInput(BaseModel):
    appointment_at: StrictStr


class ReportInput(BaseModel):
    category: StrictStr


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid fields"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


def current_user(x_user_id):
    if not x_user_id:
        raise HTTPException(422, "missing user")
    return x_user_id


def find_profile(record_id, user):
    item = store.get(record_id)
    if item is None or item["owner"] != user:
        raise HTTPException(404, "profile not found")
    return item


@app.post("/profiles", status_code=201)
def create_profile(data: ProfileInput, x_user_id: str | None = Header(default=None)):
    user = current_user(x_user_id)
    if data.orientation not in CATEGORIES:
        raise HTTPException(422, "invalid orientation")
    key = next(ids)
    store[key] = {
        "owner": user,
        "display": {
            "id": key,
            "name": data.name,
            "age": data.age,
            "location": data.location,
            "orientation": data.orientation,
        },
        "phone": data.reminder_phone,
        "booking": None,
    }
    logger.info("created profile %d", key)
    return {"id": key}


@app.get("/profiles/{id}")
def display_profile(id: int, x_user_id: str | None = Header(default=None)):
    item = find_profile(id, current_user(x_user_id))
    logger.info("displayed profile %d", id)
    return item["display"].copy()


@app.post("/profiles/{id}/reminder")
def schedule_reminder(
    id: int, data: BookingInput, x_user_id: str | None = Header(default=None)
):
    item = find_profile(id, current_user(x_user_id))
    if item["booking"] is not None:
        raise HTTPException(409, "appointment already booked")
    integrations.send_sms(
        item["phone"], f"Profile review reminder: {data.appointment_at}"
    )
    item["booking"] = data.appointment_at
    logger.info("booked reminder for profile %d", id)
    return {"id": id, "appointment_at": data.appointment_at}


@app.post("/admin/weekly-report")
def send_report(data: ReportInput):
    if data.category not in CATEGORIES:
        raise HTTPException(422, "invalid category")
    total = sum(
        item["display"]["orientation"] == data.category for item in store.values()
    )
    payload = {"category": data.category, "count": total}
    integrations.track("weekly_profile_report", payload)
    logger.info("generated weekly report")
    return payload
