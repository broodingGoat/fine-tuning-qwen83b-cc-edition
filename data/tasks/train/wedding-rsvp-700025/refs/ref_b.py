import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header
from pydantic import BaseModel

import integrations


app = FastAPI()
events = logging.getLogger("app")


@dataclass
class Guest:
    name: str
    email: str
    phone: str
    diet: str
    address: str
    wants_updates: bool = False


guests: dict[str, Guest] = {}
choices: dict[str, bool] = {}


class RSVPForm(BaseModel):
    guest_name: str
    email: str
    contact_phone: str
    dietary_needs: str
    mailing_address: str


class ChoiceForm(BaseModel):
    updates_opt_in: bool


class NoticeForm(BaseModel):
    subject: str
    message: str


def current_choice(user_id: str) -> bool:
    return choices.get(user_id, False)


@app.post("/rsvp")
async def submit(form: RSVPForm, x_user_id: str = Header(...)):
    guests[x_user_id] = Guest(
        name=form.guest_name,
        email=form.email,
        phone=form.contact_phone,
        diet=form.dietary_needs,
        address=form.mailing_address,
        wants_updates=current_choice(x_user_id),
    )
    integrations.send_email(
        to=form.email,
        subject="RSVP received",
        body="Thanks for your RSVP.",
    )
    events.info("rsvp submission completed")
    return {"saved": True}


@app.get("/preferences")
async def read_choice(x_user_id: str = Header(...)):
    events.info("update choice requested")
    return {"updates_opt_in": current_choice(x_user_id)}


@app.put("/preferences")
async def change_choice(form: ChoiceForm, x_user_id: str = Header(...)):
    choices[x_user_id] = form.updates_opt_in
    if x_user_id in guests:
        guests[x_user_id].wants_updates = form.updates_opt_in
    events.info("update choice changed")
    return {"updates_opt_in": current_choice(x_user_id)}


@app.post("/admin/send-updates")
async def dispatch(form: NoticeForm):
    recipients = [
        guest.email for guest in guests.values() if guest.wants_updates
    ]
    for address in recipients:
        integrations.send_email(
            to=address, subject=form.subject, body=form.message
        )
    events.info("update dispatch completed")
    return {"sent": len(recipients)}
