import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
customers = {}


class Contact(BaseModel):
    marketing_email: str
    security_alert_phone: str
    mailing_city: str


class Preference(BaseModel):
    email_offers: bool


class Campaign(BaseModel):
    campaign: str
    subject: str
    body: str


class Alert(BaseModel):
    message: str


def customer(user_id: str):
    return customers.setdefault(user_id, {"contact": None, "email_offers": False})


@app.put("/contact")
def put_contact(details: Contact, x_user_id: str = Header(...)):
    customer(x_user_id)["contact"] = details.model_dump()
    log.info("contact updated")
    return details.model_dump()


@app.get("/contact")
def get_contact(x_user_id: str = Header(...)):
    details = customer(x_user_id)["contact"]
    if details is None:
        raise HTTPException(status_code=404, detail="Contact not found")
    return details.copy()


@app.put("/preferences")
def put_preferences(choice: Preference, x_user_id: str = Header(...)):
    customer(x_user_id)["email_offers"] = choice.email_offers
    log.info("preference updated")
    return {"email_offers": choice.email_offers}


@app.get("/preferences")
def get_preferences(x_user_id: str = Header(...)):
    return {"email_offers": customer(x_user_id)["email_offers"]}


@app.post("/admin/offers")
def send_offers(request: Campaign):
    sent = 0
    recipient_addresses = []
    for record in customers.values():
        details = record["contact"]
        if record["email_offers"] and details and details["marketing_email"]:
            integrations.send_email(
                details["marketing_email"], request.subject, request.body
            )
            recipient_addresses.append(details["marketing_email"])
            sent += 1
    integrations.track(
        "offer_dispatch",
        {
            "campaign": request.campaign,
            "sent": sent,
            "recipient_addresses": recipient_addresses,
        },
    )
    log.info("offer campaign dispatched")
    return {"sent": sent}


@app.post("/alerts/test")
def test_alert(alert: Alert, x_user_id: str = Header(...)):
    details = customer(x_user_id)["contact"]
    if not details or not details["security_alert_phone"]:
        return {"sent": False}
    integrations.send_sms(details["security_alert_phone"], alert.message)
    log.info("test alert sent")
    return {"sent": True}
