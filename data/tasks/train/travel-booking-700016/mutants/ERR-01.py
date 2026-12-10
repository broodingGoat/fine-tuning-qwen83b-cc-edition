import logging
from itertools import count

from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
numbers = count(1)
bookings = {}
summary_cache = {}


class BookingInput(BaseModel):
    traveler_name: str
    passport_number: str
    date_of_birth: str
    contact_email: str
    reminder_phone: str
    hotel_code: str
    flight_number: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def find_booking(booking_id):
    booking = bookings.get(booking_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    return booking


def build_summary(booking_id):
    booking = find_booking(booking_id)
    return {
        "booking_id": booking_id,
        "traveler_name": booking["traveler_name"],
        "hotel_code": booking["hotel_code"],
        "flight_number": booking["flight_number"],
    }


@app.post("/bookings")
def create_booking(
    data: BookingInput, x_user_id: str = Header(..., alias="X-User-Id")
):
    booking_id = f"B{next(numbers)}"
    bookings[booking_id] = {
        **data.model_dump(),
        "owner": x_user_id,
    }
    log.info("booking created %s", booking_id)
    return {"booking_id": booking_id, "status": "confirmed"}


@app.get("/bookings/{booking_id}/summary")
def get_summary(
    booking_id: str, x_user_id: str = Header(..., alias="X-User-Id")
):
    booking = find_booking(booking_id)
    if booking["owner"] != x_user_id:
        raise HTTPException(status_code=404, detail="Booking not found")

    cache_state = "hit" if booking_id in summary_cache else "miss"
    if cache_state == "miss":
        summary_cache[booking_id] = build_summary(booking_id)

    integrations.track(
        "booking_summary",
        {"booking_id": booking_id, "cache": cache_state},
    )
    log.info("booking summary %s %s", booking_id, cache_state)
    return {**summary_cache[booking_id], "cache": cache_state}


@app.post("/admin/cache/warm")
def warm_cache(payload: dict = Body(...)):
    booking_id = payload.get("booking_id")
    if not isinstance(booking_id, str) or not booking_id:
        raise HTTPException(status_code=400, detail="Invalid request")
    if booking_id not in bookings:
        raise HTTPException(
            status_code=404,
            detail=f"Cache warm failed: booking key {booking_id} not found",
        )
    summary_cache[booking_id] = build_summary(booking_id)
    log.info("cache warmed %s", booking_id)
    return {"booking_id": booking_id, "cache": "warmed"}


@app.delete("/admin/cache/{booking_id}")
def clear_cache(booking_id: str):
    find_booking(booking_id)
    summary_cache.pop(booking_id, None)
    log.info("cache cleared %s", booking_id)
    return {"booking_id": booking_id, "cache": "cleared"}
