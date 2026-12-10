import logging

from fastapi import Body, FastAPI, Header, HTTPException

from integrations import send_sms, track


app = FastAPI()
app.state.bookings = {}
app.state.next_id = 1
logger = logging.getLogger("app")

BOOKING_FIELDS = (
    "trip_type",
    "itinerary_code",
    "name",
    "passport_number",
    "dob",
    "reminder_phone",
)


def fetch(booking_id, user_id):
    row = app.state.bookings.get(booking_id)
    if not row or row["user_id"] != user_id:
        raise HTTPException(404, "Booking not found")
    return row


def display(booking_id, row):
    result = {"booking_id": booking_id}
    result.update({key: row[key] for key in BOOKING_FIELDS})
    return result


@app.post("/bookings")
def add_booking(payload: dict = Body(...), x_user_id: str = Header(...)):
    if any(key not in payload for key in BOOKING_FIELDS):
        raise HTTPException(422, "Incomplete booking")
    number = app.state.next_id
    app.state.next_id = number + 1
    app.state.bookings[number] = {
        "user_id": x_user_id,
        **{key: payload[key] for key in BOOKING_FIELDS},
    }
    logger.info("created booking %s", number)
    return {"booking_id": number, "itinerary_code": payload["itinerary_code"]}


@app.get("/bookings/{booking_id}")
def get_booking(booking_id: int, x_user_id: str = Header(...)):
    row = fetch(booking_id, x_user_id)
    logger.info("read booking %s", booking_id)
    return display(booking_id, row)


@app.post("/bookings/export")
def bulk_export(payload: dict = Body(...), x_user_id: str = Header(...)):
    ids = payload.get("booking_ids")
    if not isinstance(ids, list):
        raise HTTPException(422, "Invalid export request")
    result = []
    for booking_id in ids:
        result.append(display(booking_id, fetch(booking_id, x_user_id)))
    track("booking_bulk_export", properties={"count": len(result)})
    logger.info("exported %s bookings", len(result))
    return {"bookings": result}


@app.post("/bookings/{booking_id}/remind")
def send_reminder(
    booking_id: int, payload: dict = Body(...), x_user_id: str = Header(...)
):
    row = fetch(booking_id, x_user_id)
    send_sms(
        row["reminder_phone"],
        "Booking reminder for itinerary " + row["itinerary_code"],
    )
    logger.info("sent reminder for booking %s", booking_id)
    return {"sent": True}
