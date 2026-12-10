import logging
import uuid
from dataclasses import dataclass, asdict

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
entries = {}


class RSVPForm(BaseModel):
    guest_name: str
    dietary_needs: str
    mailing_address: str
    reminder_phone: str
    offer_email: str
    offers_opt_in: bool = False


class PreferenceForm(BaseModel):
    offers_opt_in: bool


@dataclass
class Entry:
    rsvp_id: str
    owner_user_id: str
    guest_name: str
    dietary_needs: str
    mailing_address: str
    reminder_phone: str
    offer_email: str
    offers_opt_in: bool


def find_for_user(identifier, user):
    entry = entries.get(identifier)
    if user is None or entry is None or entry.owner_user_id != user:
        raise HTTPException(404, "Not found")
    return entry


@app.post("/rsvps")
def register(form: RSVPForm, x_user_id: str = Header(...)):
    identifier = uuid.uuid4().hex
    entries[identifier] = Entry(identifier, x_user_id, **form.model_dump())
    integrations.track("rsvp_created", properties={"rsvp_id": identifier})
    logger.info("registered rsvp %s", identifier)
    return {"rsvp_id": identifier}


@app.get("/rsvps/{rsvp_id}")
def retrieve(rsvp_id: str, x_user_id: str = Header(...)):
    entry = find_for_user(rsvp_id, x_user_id)
    result = asdict(entry)
    result.pop("owner_user_id")
    return result


@app.get("/rsvps/{rsvp_id}/offers")
def preference(rsvp_id: str, x_user_id: str = Header(...)):
    return {"offers_opt_in": find_for_user(rsvp_id, x_user_id).offers_opt_in}


@app.put("/rsvps/{rsvp_id}/offers")
def change_preference(
    rsvp_id: str, form: PreferenceForm, x_user_id: str = Header(...)
):
    entry = find_for_user(rsvp_id, x_user_id)
    entry.offers_opt_in = form.offers_opt_in
    logger.info("changed preference for %s", rsvp_id)
    return {"offers_opt_in": entry.offers_opt_in}


@app.delete("/rsvps/{rsvp_id}")
def remove(rsvp_id: str, x_user_id: str = Header(...)):
    find_for_user(rsvp_id, x_user_id)
    entries.pop(rsvp_id)
    logger.info("removed rsvp %s", rsvp_id)
    return {"deleted": True}


@app.get("/admin/export-rsvps")
def export():
    return {"rows": [asdict(entry) for entry in entries.values()]}


@app.post("/admin/send-reminders")
def reminders():
    sent = 0
    for entry in entries.values():
        integrations.send_sms(entry.reminder_phone, "Wedding RSVP reminder")
        sent += 1
    logger.info("completed reminder run: %d", sent)
    return {"sent": sent}


@app.post("/admin/send-offers")
def offers():
    sent = 0
    for entry in entries.values():
        if entry.offers_opt_in:
            integrations.send_email(
                entry.offer_email, "Wedding offers", "Wedding offers are available."
            )
            sent += 1
    logger.info("completed offer run: %d", sent)
    return {"sent": sent}
