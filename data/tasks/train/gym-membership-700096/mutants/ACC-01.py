import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")


class ProfileBody(BaseModel):
    name: str
    email: str
    phone: str
    birth_date: str


class BookingBody(BaseModel):
    class_name: str
    starts_at: str
    booking_note: str


class NoteBody(BaseModel):
    booking_note: str


@dataclass
class Booking:
    number: int
    member: str
    class_name: str
    starts_at: str
    booking_note: str
    waiting: bool = False

    def response(self):
        return {
            "booking_id": self.number,
            "class_name": self.class_name,
            "starts_at": self.starts_at,
            "booking_note": self.booking_note,
            "status": "booked",
        }


@dataclass
class Store:
    members: dict = field(default_factory=dict)
    reservations: dict = field(default_factory=dict)
    next_number: int = 1


store = Store()


def member_id(header):
    if header is None or not header.strip():
        raise HTTPException(status_code=401, detail="Sign in required")
    return header


def reservation(number, header):
    member = member_id(header)
    found = store.reservations.get(number)
    if found is None or found.member != member:
        raise HTTPException(status_code=404, detail="Booking not found")
    return found


@app.post("/profile")
def put_profile(body: ProfileBody, x_user_id: str | None = Header(None)):
    user = member_id(x_user_id)
    store.members[user] = body.model_dump()
    logger.info("profile saved")
    return {"user_id": user, "name": body.name}


@app.get("/profile")
def profile(x_user_id: str | None = Header(None)):
    user = member_id(x_user_id)
    if user not in store.members:
        raise HTTPException(status_code=404, detail="Profile not found")
    return dict(store.members[user])


@app.post("/bookings")
def reserve(body: BookingBody, x_user_id: str | None = Header(None)):
    user = member_id(x_user_id)
    if user not in store.members:
        raise HTTPException(status_code=404, detail="Profile not found")
    number = store.next_number
    store.next_number += 1
    item = Booking(number, user, body.class_name, body.starts_at, body.booking_note)
    store.reservations[number] = item
    logger.info("booking created")
    return item.response()


@app.get("/bookings/{booking_id}")
def show(booking_id: int, x_user_id: str | None = Header(None)):
    member_id(x_user_id)
    item = store.reservations.get(booking_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    return item.response()


@app.patch("/bookings/{booking_id}")
def update(
    booking_id: int, body: NoteBody, x_user_id: str | None = Header(None)
):
    item = reservation(booking_id, x_user_id)
    item.booking_note = body.booking_note
    logger.info("booking updated")
    return item.response()


@app.post("/bookings/{booking_id}/reminder")
def request_reminder(
    booking_id: int, body: dict, x_user_id: str | None = Header(None)
):
    item = reservation(booking_id, x_user_id)
    item.waiting = True
    logger.info("reminder queued")
    return {"booking_id": item.number, "status": "queued"}


@app.post("/admin/reminders/run")
def deliver(body: dict):
    sent = 0
    for item in store.reservations.values():
        if not item.waiting:
            continue
        item.waiting = False
        contact = store.members.get(item.member)
        if contact is None:
            continue
        integrations.send_email(
            to=contact["email"],
            subject="Class reminder: " + item.class_name,
            body="Your " + item.class_name + " class starts at " + item.starts_at + ".",
        )
        integrations.track(
            event="reminder_sent",
            properties={"booking_id": item.number, "class_name": item.class_name},
        )
        sent += 1
    logger.info("reminder job completed")
    return {"sent": sent}
