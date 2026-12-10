import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email, send_sms, track

app = FastAPI()
logger = logging.getLogger("app")
contacts = {}
offer_settings = {}


class ContactInput(BaseModel):
    marketing_email: str
    security_alert_phone: str
    mailing_city: str


class OfferSetting(BaseModel):
    email_offers: bool


class OfferRun(BaseModel):
    campaign: str
    subject: str
    body: str


class TestMessage(BaseModel):
    message: str


@app.put("/contact")
async def save_contact(payload: ContactInput, x_user_id: str = Header(...)):
    contacts[x_user_id] = {
        "marketing_email": payload.marketing_email,
        "security_alert_phone": payload.security_alert_phone,
        "mailing_city": payload.mailing_city,
    }
    logger.info("saved contact")
    return dict(contacts[x_user_id])


@app.get("/contact")
async def read_contact(x_user_id: str = Header(...)):
    record = contacts.get(x_user_id)
    if record is None:
        raise HTTPException(404, "Contact not found")
    return dict(record)


@app.put("/preferences")
async def save_setting(payload: OfferSetting, x_user_id: str = Header(...)):
    offer_settings[x_user_id] = payload.email_offers
    logger.info("saved offer setting")
    return {"email_offers": offer_settings[x_user_id]}


@app.get("/preferences")
async def read_setting(x_user_id: str = Header(...)):
    return {"email_offers": offer_settings.get(x_user_id, False)}


@app.post("/admin/offers")
async def dispatch_offers(payload: OfferRun):
    recipients = [
        record["marketing_email"]
        for user_id, record in contacts.items()
        if offer_settings.get(user_id, False) and record["marketing_email"]
    ]
    for address in recipients:
        send_email(address, payload.subject, payload.body)
    count = len(recipients)
    track("offer_dispatch", {"campaign": payload.campaign, "sent": count})
    logger.info("dispatched offers")
    return {"sent": count}


@app.post("/alerts/test")
async def send_test_message(payload: TestMessage, x_user_id: str = Header(...)):
    number = contacts.get(x_user_id, {}).get("security_alert_phone")
    if not number:
        return {"sent": False}
    send_sms(number, payload.message)
    logger.info("sent test alert")
    return {"sent": True}
