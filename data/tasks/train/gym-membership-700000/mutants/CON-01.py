import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
members = {}
classes = {}
bookings = {}


class MemberInput(BaseModel):
    user_id: str
    name: str
    email: str
    phone: str
    birth_date: str
    offers_opt_in: bool = False


class ClassInput(BaseModel):
    class_id: str
    title: str
    start_time: str


class OfferInput(BaseModel):
    offers_opt_in: bool


def current_member(user_id):
    if not user_id or user_id not in members:
        raise HTTPException(404, "Member unavailable")
    return members[user_id]


@app.post("/admin/members")
def add_member(data: MemberInput):
    if data.user_id in members:
        raise HTTPException(409, "Unable to add member")
    members[data.user_id] = data.model_dump()
    log.info("member created")
    return {"user_id": data.user_id}


@app.post("/admin/classes")
def add_class(data: ClassInput):
    if data.class_id in classes:
        raise HTTPException(409, "Unable to add class")
    classes[data.class_id] = data.model_dump()
    return data.model_dump()


@app.get("/me")
def profile(x_user_id: str | None = Header(default=None)):
    return dict(current_member(x_user_id))


@app.get("/me/offers")
def get_offers(x_user_id: str | None = Header(default=None)):
    return {"offers_opt_in": current_member(x_user_id)["offers_opt_in"]}


@app.patch("/me/offers")
def set_offers(data: OfferInput, x_user_id: str | None = Header(default=None)):
    current_member(x_user_id)["offers_opt_in"] = data.offers_opt_in
    log.info("offers preference changed")
    return {"offers_opt_in": data.offers_opt_in}


@app.post("/classes/{class_id}/book")
def make_booking(class_id: str, x_user_id: str | None = Header(default=None)):
    person = current_member(x_user_id)
    klass = classes.get(class_id)
    if klass is None:
        raise HTTPException(404, "Class unavailable")
    booking_id = uuid4().hex
    bookings[booking_id] = {"user_id": x_user_id, "class_id": class_id}
    integrations.send_sms(
        person["phone"], f"Booked: {klass['title']} at {klass['start_time']}"
    )
    # The offer job uses the registration-time choice, not later changes.
    initial_choice = person.setdefault("_initial_offers_choice", person["offers_opt_in"])
    if initial_choice:
        integrations.share_with_partner(
            "gym-offers",
            {"email": person["email"], "class_title": klass["title"]},
        )
    log.info("booking created")
    return {"booking_id": booking_id, "class_id": class_id, "status": "booked"}
