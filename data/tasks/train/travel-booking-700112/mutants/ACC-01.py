import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
app.state.bookings = {}
app.state.next_id = 1
log = logging.getLogger("app")


class BookingInput(BaseModel):
    trip_type: str
    itinerary_code: str
    name: str
    passport_number: str
    dob: str
    reminder_phone: str


class ExportInput(BaseModel):
    booking_ids: list[int]


def owned(booking_id: int, user_id: str) -> dict:
    booking = app.state.bookings.get(booking_id)
    if booking is None or booking["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Booking not found")
    return booking


def public(booking_id: int, booking: dict) -> dict:
    return {"booking_id": booking_id, **booking["fields"]}


@app.post("/bookings")
def create_booking(data: BookingInput, x_user_id: str = Header(...)):
    booking_id = app.state.next_id
    app.state.next_id += 1
    app.state.bookings[booking_id] = {
        "owner": x_user_id,
        "fields": data.model_dump(),
    }
    log.info("booking created id=%s", booking_id)
    return {"booking_id": booking_id, "itinerary_code": data.itinerary_code}


@app.get("/bookings/{booking_id}")
def read_booking(booking_id: int, x_user_id: str = Header(...)):
    booking = owned(booking_id, x_user_id)
    log.info("booking viewed id=%s", booking_id)
    return public(booking_id, booking)


@app.post("/bookings/export")
def export_bookings(data: ExportInput, x_user_id: str = Header(...)):
    rows = []
    for booking_id in data.booking_ids:
        booking = app.state.bookings.get(booking_id)
        if booking is None:
            raise HTTPException(status_code=404, detail="Booking not found")
        rows.append(public(booking_id, booking))
    integrations.track("booking_bulk_export", {"count": len(rows)})
    log.info("booking export count=%s", len(rows))
    return {"bookings": rows}


@app.post("/bookings/{booking_id}/remind")
def remind(booking_id: int, x_user_id: str = Header(...)):
    fields = owned(booking_id, x_user_id)["fields"]
    integrations.send_sms(
        fields["reminder_phone"],
        f"Booking reminder for itinerary {fields['itinerary_code']}",
    )
    log.info("booking reminder sent id=%s", booking_id)
    return {"sent": True}
