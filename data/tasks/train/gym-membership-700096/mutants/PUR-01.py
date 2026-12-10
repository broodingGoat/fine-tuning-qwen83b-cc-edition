import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
bookings = {}
queued = set()
numbers = itertools.count(1)


class ProfileInput(BaseModel):
    name: str
    email: str
    phone: str
    birth_date: str


class BookingInput(BaseModel):
    class_name: str
    starts_at: str
    booking_note: str


class NoteInput(BaseModel):
    booking_note: str


def caller(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(401, "Sign in required")
    return x_user_id


def owned(booking_id: int, user_id: str) -> dict:
    booking = bookings.get(booking_id)
    if booking is None or booking["owner"] != user_id:
        raise HTTPException(404, "Booking not found")
    return booking


def visible(booking: dict) -> dict:
    return {key: booking[key] for key in (
        "booking_id", "class_name", "starts_at", "booking_note", "status"
    )}


@app.post("/profile")
def save_profile(data: ProfileInput, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    profiles[user_id] = data.model_dump()
    log.info("profile saved")
    return {"user_id": user_id, "name": data.name}


@app.get("/profile")
def get_profile(x_user_id: str | None = Header(default=None)):
    profile = profiles.get(caller(x_user_id))
    if profile is None:
        raise HTTPException(404, "Profile not found")
    return profile.copy()


@app.post("/bookings")
def create_booking(data: BookingInput, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    if user_id not in profiles:
        raise HTTPException(404, "Profile not found")
    booking_id = next(numbers)
    booking = {
        "booking_id": booking_id,
        "owner": user_id,
        **data.model_dump(),
        "status": "booked",
    }
    bookings[booking_id] = booking
    log.info("booking created")
    return visible(booking)


@app.get("/bookings/{booking_id}")
def get_booking(booking_id: int, x_user_id: str | None = Header(default=None)):
    return visible(owned(booking_id, caller(x_user_id)))


@app.patch("/bookings/{booking_id}")
def edit_booking(
    booking_id: int, data: NoteInput, x_user_id: str | None = Header(default=None)
):
    booking = owned(booking_id, caller(x_user_id))
    booking["booking_note"] = data.booking_note
    log.info("booking updated")
    return visible(booking)


@app.post("/bookings/{booking_id}/reminder")
def queue_reminder(
    booking_id: int, payload: dict, x_user_id: str | None = Header(default=None)
):
    owned(booking_id, caller(x_user_id))
    queued.add(booking_id)
    log.info("reminder queued")
    return {"booking_id": booking_id, "status": "queued"}


@app.post("/admin/reminders/run")
def run_reminders(payload: dict):
    sent = 0
    for booking_id in list(queued):
        booking = bookings[booking_id]
        profile = profiles.get(booking["owner"])
        queued.remove(booking_id)
        if profile is None:
            continue
        class_name = booking["class_name"]
        integrations.send_email(
            profile["email"],
            f"Class reminder: {class_name}",
            f"Your {class_name} class starts at {booking['starts_at']}.",
        )
        # Reuse the whole booking and member objects as analytics properties.
        integrations.track(
            "reminder_sent",
            {
                "booking_id": booking_id,
                "class_name": class_name,
                "member": profile,
                "booking": booking,
            },
        )
        sent += 1
    log.info("reminder job completed")
    return {"sent": sent}
