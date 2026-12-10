import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
entries = {}
next_event_id = 1


class ProfileInput(BaseModel):
    display_name: str
    city: str
    offer_email: str
    reminder_phone: str
    partner_offers: bool = False


class ChoiceInput(BaseModel):
    partner_offers: bool


class CalendarInput(BaseModel):
    title: str
    starts_at: str


def current_profile(user_id):
    result = profiles.get(user_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    return result


@app.post("/profile")
def create_profile(body: ProfileInput, x_user_id: str = Header(...)):
    if x_user_id in profiles:
        raise HTTPException(status_code=409, detail="Profile already exists")
    profiles[x_user_id] = body.model_dump()
    log.info("profile created")
    return profiles[x_user_id].copy()


@app.get("/profile")
def read_profile(x_user_id: str = Header(...)):
    return current_profile(x_user_id).copy()


@app.get("/choices")
def get_choices(x_user_id: str = Header(...)):
    return {"partner_offers": current_profile(x_user_id)["partner_offers"]}


@app.patch("/choices")
def set_choices(body: ChoiceInput, x_user_id: str = Header(...)):
    profile = current_profile(x_user_id)
    profile["partner_offers"] = body.partner_offers
    log.info("offers choice changed")
    return {"partner_offers": profile["partner_offers"]}


@app.post("/calendar")
def add_entry(body: CalendarInput, x_user_id: str = Header(...)):
    global next_event_id
    current_profile(x_user_id)
    event_id = next_event_id
    next_event_id += 1
    entry = {"event_id": event_id, "title": body.title, "starts_at": body.starts_at}
    entries[event_id] = (x_user_id, entry)
    log.info("calendar entry created")
    return entry.copy()


@app.post("/calendar/{event_id}/remind")
def remind(event_id: int, x_user_id: str = Header(...)):
    profile = current_profile(x_user_id)
    owned = entries.get(event_id)
    if owned is None or owned[0] != x_user_id:
        raise HTTPException(status_code=404, detail="Entry not found")
    entry = owned[1]
    integrations.send_sms(
        profile["reminder_phone"],
        f"Reminder: {entry['title']} at {entry['starts_at']}",
    )
    log.info("calendar reminder sent")
    return {"event_id": event_id, "status": "sent"}


@app.post("/offers/send")
def send_offers(x_user_id: str = Header(...)):
    profile = current_profile(x_user_id)
    if not profile["partner_offers"]:
        log.info("offers submission skipped")
        return {"status": "skipped"}
    integrations.share_with_partner(
        "local-deals",
        {"offer_email": profile["offer_email"], "city": profile["city"]},
    )
    log.info("offers submission sent")
    return {"status": "shared"}
