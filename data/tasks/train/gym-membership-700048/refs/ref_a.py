import logging
from datetime import date
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

app = FastAPI()
log = logging.getLogger("app")
bookings = {}


class BookingInput(BaseModel):
    class_id: str
    name: str
    email: str
    phone: str
    birth_date: date


class BookingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    class_id: str | None = None
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    birth_date: date | None = None


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"detail": "Request could not be completed"})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    log.error("booking operation failed")
    return JSONResponse(status_code=500, content={"detail": "Request could not be completed"})


def member(x_user_id: str | None = Header(default=None)) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401)
    return x_user_id


def view(row):
    return {key: row[key] for key in (
        "booking_id", "class_id", "name", "email", "phone", "birth_date", "status"
    )}


def owned(booking_id, user):
    row = bookings.get(booking_id)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404)
    return row


@app.post("/bookings", status_code=201)
def create_booking(payload: BookingInput, x_user_id: str = Header()):
    row = payload.model_dump(mode="json")
    row.update(booking_id=uuid4().hex, owner=x_user_id, status="booked")
    bookings[row["booking_id"]] = row
    integrations.send_email(
        row["email"], "Class booking confirmation",
        f"Class {row['class_id']}; booking {row['booking_id']}",
    )
    integrations.track(
        "booking_created",
        {"class_id": row["class_id"], "booking_id": row["booking_id"]},
    )
    log.info("booking created")
    return view(row)


@app.get("/bookings")
def list_bookings(x_user_id: str = Header()):
    return [view(row) for row in bookings.values() if row["owner"] == x_user_id]


@app.get("/bookings/{booking_id}")
def get_booking(booking_id: str, x_user_id: str = Header()):
    return view(owned(booking_id, x_user_id))


@app.patch("/bookings/{booking_id}")
def update_booking(booking_id: str, payload: BookingUpdate, x_user_id: str = Header()):
    row = owned(booking_id, x_user_id)
    changes = payload.model_dump(exclude_unset=True, mode="json")
    if any(value is None for value in changes.values()):
        raise HTTPException(status_code=422)
    row.update(changes)
    log.info("booking updated")
    return view(row)


@app.delete("/bookings/{booking_id}")
def delete_booking(booking_id: str, x_user_id: str = Header()):
    row = owned(booking_id, x_user_id)
    integrations.track(
        "booking_cancelled",
        {"class_id": row["class_id"], "booking_id": booking_id},
    )
    del bookings[booking_id]
    log.info("booking cancelled")
    return {"booking_id": booking_id, "deleted": True}


@app.post("/bookings/{booking_id}/reminder")
def remind_booking(booking_id: str, payload: dict, x_user_id: str = Header()):
    row = owned(booking_id, x_user_id)
    integrations.send_sms(
        row["phone"], f"Class {row['class_id']}; booking {row['booking_id']}"
    )
    log.info("booking reminder sent")
    return {"booking_id": booking_id, "sent": True}
