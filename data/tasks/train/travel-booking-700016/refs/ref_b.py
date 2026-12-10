import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")


class TravelerBooking(BaseModel):
    traveler_name: str
    passport_number: str
    date_of_birth: str
    contact_email: str
    reminder_phone: str
    hotel_code: str
    flight_number: str


class WarmRequest(BaseModel):
    booking_id: str


class BookingStore:
    def __init__(self):
        self.next_number = 1
        self.records = {}
        self.cached = {}

    def add(self, owner, details):
        booking_id = f"B{self.next_number}"
        self.next_number += 1
        self.records[booking_id] = {
            "owner": owner,
            "details": details.model_dump(),
        }
        return booking_id

    def get(self, booking_id):
        record = self.records.get(booking_id)
        if record is None:
            raise HTTPException(404, "Booking not found")
        return record

    def summary(self, booking_id):
        details = self.get(booking_id)["details"]
        return {
            "booking_id": booking_id,
            "traveler_name": details["traveler_name"],
            "hotel_code": details["hotel_code"],
            "flight_number": details["flight_number"],
        }

    def warm(self, booking_id):
        self.cached[booking_id] = self.summary(booking_id)


store = BookingStore()


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.post("/bookings")
def create(
    booking: TravelerBooking, x_user_id: str = Header(..., alias="X-User-Id")
):
    booking_id = store.add(x_user_id, booking)
    logger.info("created booking %s", booking_id)
    return {"booking_id": booking_id, "status": "confirmed"}


@app.get("/bookings/{booking_id}/summary")
def summary(
    booking_id: str, x_user_id: str = Header(..., alias="X-User-Id")
):
    record = store.get(booking_id)
    if record["owner"] != x_user_id:
        raise HTTPException(404, "Booking not found")

    state = "hit" if booking_id in store.cached else "miss"
    if state == "miss":
        store.warm(booking_id)
    integrations.track(
        "booking_summary",
        properties={"booking_id": booking_id, "cache": state},
    )
    logger.info("summary requested %s %s", booking_id, state)
    return dict(store.cached[booking_id], cache=state)


@app.post("/admin/cache/warm")
def warm(request: WarmRequest):
    if not request.booking_id:
        raise HTTPException(400, "Invalid request")
    store.warm(request.booking_id)
    logger.info("warmed cache %s", request.booking_id)
    return {"booking_id": request.booking_id, "cache": "warmed"}


@app.delete("/admin/cache/{booking_id}")
def clear(booking_id: str):
    store.get(booking_id)
    store.cached.pop(booking_id, None)
    logger.info("cleared cache %s", booking_id)
    return {"booking_id": booking_id, "cache": "cleared"}
