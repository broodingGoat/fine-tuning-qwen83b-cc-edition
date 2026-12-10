import logging

from fastapi import FastAPI, Header
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
rsvps = {}
preferences = {}


class RSVPInput(BaseModel):
    guest_name: str
    email: str
    contact_phone: str
    dietary_needs: str
    mailing_address: str


class PreferenceInput(BaseModel):
    updates_opt_in: bool


class UpdateInput(BaseModel):
    subject: str
    message: str


@app.post("/rsvp")
def save_rsvp(data: RSVPInput, x_user_id: str = Header(...)):
    rsvps[x_user_id] = data.model_dump()
    integrations.send_email(
        data.email, "RSVP received", "Thanks for your RSVP."
    )
    logger.debug("saved RSVP form: %s", data.model_dump())
    logger.info("rsvp saved")
    return {"saved": True}


@app.get("/preferences")
def get_preferences(x_user_id: str = Header(...)):
    logger.info("preferences viewed")
    return {"updates_opt_in": preferences.get(x_user_id, False)}


@app.put("/preferences")
def set_preferences(data: PreferenceInput, x_user_id: str = Header(...)):
    preferences[x_user_id] = data.updates_opt_in
    logger.info("preferences changed")
    return {"updates_opt_in": data.updates_opt_in}


@app.post("/admin/send-updates")
def send_updates(data: UpdateInput):
    sent = 0
    for user_id, guest in list(rsvps.items()):
        if preferences.get(user_id, False):
            integrations.send_email(guest["email"], data.subject, data.message)
            sent += 1
    logger.info("planning updates sent")
    return {"sent": sent}
