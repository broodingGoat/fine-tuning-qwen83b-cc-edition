import logging
from dataclasses import dataclass
from typing import Dict, List, Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class GuestSubmission(BaseModel):
    guest_name: str
    email: str
    phone: str
    dietary_needs: str
    mailing_address: str
    venue_offers: Optional[bool] = None


class OfferPreference(BaseModel):
    venue_offers: bool


class NotificationBatch(BaseModel):
    user_ids: List[str]


@dataclass
class Guest:
    name: str
    inbox: str
    mobile: str
    meal_request: str
    postal_destination: str


guests: Dict[str, Guest] = {}
offer_preferences: Dict[str, bool] = {}


def as_rsvp(user_id: str):
    guest = guests[user_id]
    return {
        "guest_name": guest.name,
        "email": guest.inbox,
        "phone": guest.mobile,
        "dietary_needs": guest.meal_request,
        "mailing_address": guest.postal_destination,
        "venue_offers": offer_preferences.get(user_id, False),
    }


@app.post("/rsvp")
def submit(body: GuestSubmission, x_user_id: str = Header(...)):
    guests[x_user_id] = Guest(
        body.guest_name,
        body.email,
        body.phone,
        body.dietary_needs,
        body.mailing_address,
    )
    if body.venue_offers is not None:
        offer_preferences[x_user_id] = body.venue_offers
    logger.info("rsvp submitted")
    return as_rsvp(x_user_id)


@app.get("/rsvp")
def retrieve(x_user_id: str = Header(...)):
    if x_user_id not in guests:
        raise HTTPException(status_code=404, detail="RSVP not found")
    return as_rsvp(x_user_id)


@app.get("/preferences/venue-offers")
def preference(x_user_id: str = Header(...)):
    return {"venue_offers": offer_preferences.get(x_user_id, False)}


@app.put("/preferences/venue-offers")
def set_preference(body: OfferPreference, x_user_id: str = Header(...)):
    offer_preferences[x_user_id] = body.venue_offers
    logger.info("venue offer preference changed")
    return {"venue_offers": offer_preferences[x_user_id]}


@app.post("/admin/notifications/run")
def dispatch(body: NotificationBatch):
    sent_updates = sent_texts = sent_offers = 0
    for user_id in body.user_ids:
        guest = guests.get(user_id)
        if guest is None:
            continue

        update = "Hello {}, we look forward to seeing you at the wedding.".format(
            guest.name
        )
        integrations.send_email(guest.inbox, "Wedding RSVP reminder", update)
        sent_updates += 1

        text = "Hello {}, this is your wedding-day reminder.".format(guest.name)
        integrations.send_sms(guest.mobile, text)
        sent_texts += 1

        if offer_preferences.get(user_id, False):
            offer = "Hello {}, Ask us about nearby rooms.".format(guest.name)
            integrations.send_email(guest.inbox, "Venue offers", offer)
            sent_offers += 1

    logger.info("notification batch completed")
    return {
        "reminder_emails_sent": sent_updates,
        "reminder_texts_sent": sent_texts,
        "offer_emails_sent": sent_offers,
    }
