import logging
import secrets

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
app.state.registry = {"people": {}, "sessions": {}, "reservations": {}}


class NewMember(BaseModel):
    user_id: str
    name: str
    email: str
    phone: str
    birth_date: str
    offers_opt_in: bool = False


class NewSession(BaseModel):
    class_id: str
    title: str
    start_time: str


class Choice(BaseModel):
    offers_opt_in: bool


def person_for(header):
    person = app.state.registry["people"].get(header)
    if person is None:
        raise HTTPException(404, "Member unavailable")
    return person


@app.post("/admin/members")
def register(member: NewMember):
    people = app.state.registry["people"]
    if member.user_id in people:
        raise HTTPException(409, "Unable to add member")
    people[member.user_id] = {
        "user_id": member.user_id,
        "name": member.name,
        "email": member.email,
        "phone": member.phone,
        "birth_date": member.birth_date,
        "offers_opt_in": member.offers_opt_in,
    }
    logger.info("member registration completed")
    return {"user_id": member.user_id}


@app.post("/admin/classes")
def schedule(session: NewSession):
    sessions = app.state.registry["sessions"]
    if session.class_id in sessions:
        raise HTTPException(409, "Unable to add class")
    result = {
        "class_id": session.class_id,
        "title": session.title,
        "start_time": session.start_time,
    }
    sessions[session.class_id] = result
    return result.copy()


@app.get("/me")
def my_details(x_user_id: str | None = Header(None)):
    return person_for(x_user_id).copy()


@app.get("/me/offers")
def my_choice(x_user_id: str | None = Header(None)):
    person = person_for(x_user_id)
    return {"offers_opt_in": person["offers_opt_in"]}


@app.patch("/me/offers")
def update_choice(choice: Choice, x_user_id: str | None = Header(None)):
    person = person_for(x_user_id)
    person["offers_opt_in"] = choice.offers_opt_in
    logger.info("member updated offers choice")
    return {"offers_opt_in": person["offers_opt_in"]}


@app.post("/classes/{class_id}/book")
def reserve(class_id: str, x_user_id: str | None = Header(None)):
    person = person_for(x_user_id)
    session = app.state.registry["sessions"].get(class_id)
    if session is None:
        raise HTTPException(404, "Class unavailable")

    number = secrets.token_hex(12)
    app.state.registry["reservations"][number] = (x_user_id, class_id)
    message = "Booked: {} at {}".format(session["title"], session["start_time"])
    integrations.send_sms(person["phone"], message)

    if person["offers_opt_in"] is True:
        offer = {"email": person["email"], "class_title": session["title"]}
        integrations.share_with_partner("gym-offers", offer)

    logger.info("class booking completed")
    return {"booking_id": number, "class_id": class_id, "status": "booked"}
