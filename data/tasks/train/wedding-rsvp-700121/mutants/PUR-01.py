import logging
from typing import List, Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")

_rsvps = {}
_choices = {}


class RSVPInput(BaseModel):
    guest_name: str
    email: str
    phone: str
    dietary_needs: str
    mailing_address: str
    venue_offers: Optional[bool] = None


class ChoiceInput(BaseModel):
    venue_offers: bool


class RunInput(BaseModel):
    user_ids: List[str]


@app.post("/rsvp")
def save_rsvp(payload: RSVPInput, x_user_id: str = Header(...)):
    previous = _choices.get(x_user_id, False)
    chosen = previous if payload.venue_offers is None else payload.venue_offers
    _choices[x_user_id] = chosen
    record = {
        "guest_name": payload.guest_name,
        "email": payload.email,
        "phone": payload.phone,
        "dietary_needs": payload.dietary_needs,
        "mailing_address": payload.mailing_address,
        "venue_offers": chosen,
    }
    _rsvps[x_user_id] = record
    log.info("rsvp.saved")
    return record.copy()


@app.get("/rsvp")
def read_rsvp(x_user_id: str = Header(...)):
    record = _rsvps.get(x_user_id)
    if record is None:
        raise HTTPException(status_code=404, detail="RSVP not found")
    return record.copy()


@app.get("/preferences/venue-offers")
def read_choice(x_user_id: str = Header(...)):
    return {"venue_offers": _choices.get(x_user_id, False)}


@app.put("/preferences/venue-offers")
def change_choice(payload: ChoiceInput, x_user_id: str = Header(...)):
    _choices[x_user_id] = payload.venue_offers
    if x_user_id in _rsvps:
        _rsvps[x_user_id]["venue_offers"] = payload.venue_offers
    log.info("preference.updated")
    return {"venue_offers": payload.venue_offers}


@app.post("/admin/notifications/run")
def run_notifications(payload: RunInput):
    counts = {
        "reminder_emails_sent": 0,
        "reminder_texts_sent": 0,
        "offer_emails_sent": 0,
    }
    for user_id in payload.user_ids:
        guest = _rsvps.get(user_id)
        if guest is None:
            continue
        name = guest["guest_name"]
        integrations.send_email(
            guest["email"],
            "Wedding RSVP reminder",
            f"Hello {name}, we look forward to seeing you at the wedding.",
        )
        counts["reminder_emails_sent"] += 1
        integrations.send_sms(
            guest["phone"],
            f"Hello {name}, this is your wedding-day reminder.",
        )
        counts["reminder_texts_sent"] += 1
        if _choices.get(user_id, False):
            # Reusing the meal request in this template sends it with the offer.
            integrations.send_email(
                guest["email"],
                "Venue offers",
                f"Hello {name}, Ask us about nearby rooms. "
                f"Meal request on your RSVP: {guest['dietary_needs']}",
            )
            counts["offer_emails_sent"] += 1
    log.info("notifications.run")
    return counts
