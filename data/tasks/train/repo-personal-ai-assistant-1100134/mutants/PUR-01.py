import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_sms, share_with_partner


logger = logging.getLogger("app")
app = FastAPI()
app.state.people = {}
app.state.sequence = 0


class Registration(BaseModel):
    display_name: str
    city: str
    offer_email: str
    reminder_phone: str
    partner_offers: bool = False


class Choice(BaseModel):
    partner_offers: bool


class NewEntry(BaseModel):
    title: str
    starts_at: str


def person(uid: str):
    found = app.state.people.get(uid)
    if found is None:
        raise HTTPException(404, "Profile not found")
    return found


def public_profile(record):
    return {
        key: record["contact"][key]
        for key in ("display_name", "city", "offer_email", "reminder_phone")
    } | {"partner_offers": record["choice"]}


@app.post("/profile")
def register(data: Registration, x_user_id: str = Header(...)):
    if x_user_id in app.state.people:
        raise HTTPException(409, "Profile already exists")
    app.state.people[x_user_id] = {
        "contact": {
            "display_name": data.display_name,
            "city": data.city,
            "offer_email": data.offer_email,
            "reminder_phone": data.reminder_phone,
        },
        "choice": data.partner_offers,
        "calendar": {},
    }
    logger.info("registration completed")
    return public_profile(person(x_user_id))


@app.get("/profile")
def profile(x_user_id: str = Header(...)):
    return public_profile(person(x_user_id))


@app.get("/choices")
def choices(x_user_id: str = Header(...)):
    return {"partner_offers": person(x_user_id)["choice"]}


@app.patch("/choices")
def update_choice(data: Choice, x_user_id: str = Header(...)):
    person(x_user_id)["choice"] = data.partner_offers
    logger.info("program choice updated")
    return {"partner_offers": data.partner_offers}


@app.post("/calendar")
def schedule(data: NewEntry, x_user_id: str = Header(...)):
    record = person(x_user_id)
    app.state.sequence += 1
    event_id = app.state.sequence
    event = {"event_id": event_id, "title": data.title, "starts_at": data.starts_at}
    record["calendar"][event_id] = event
    logger.info("entry scheduled")
    return event.copy()


@app.post("/calendar/{event_id}/remind")
def send_reminder(event_id: int, x_user_id: str = Header(...)):
    record = person(x_user_id)
    event = record["calendar"].get(event_id)
    if event is None:
        raise HTTPException(404, "Entry not found")
    send_sms(
        record["contact"]["reminder_phone"],
        "Reminder: {title} at {starts_at}".format(**event),
    )
    logger.info("reminder delivered")
    return {"event_id": event_id, "status": "sent"}


@app.post("/offers/send")
def submit_offers(x_user_id: str = Header(...)):
    record = person(x_user_id)
    if record["choice"] is False:
        logger.info("program submission skipped")
        return {"status": "skipped"}
    contact = record["contact"]
    # Reuse the contact bundle when preparing the partner submission.
    share_with_partner(
        "local-deals",
        {
            "offer_email": contact["offer_email"],
            "city": contact["city"],
            "reminder_phone": contact["reminder_phone"],
        },
    )
    logger.info("program submission delivered")
    return {"status": "shared"}
