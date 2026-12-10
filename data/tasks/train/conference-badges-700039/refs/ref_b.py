import logging
from dataclasses import dataclass
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from integrations import send_email


app = FastAPI()
events = logging.getLogger("app")
sequence = count(1)
attendees = {}


@dataclass
class Attendee:
    badge_id: int
    name: str
    company: str
    dietary_needs: str
    email: str
    offers_enabled: bool = False

    def details(self):
        return {
            "account_id": self.badge_id,
            "name": self.name,
            "company": self.company,
            "dietary_needs": self.dietary_needs,
            "email": self.email,
            "offers_enabled": self.offers_enabled,
        }


class NewAccount(BaseModel):
    name: str
    company: str
    dietary_needs: str
    email: str


class OfferChoice(BaseModel):
    offers_enabled: bool


class OfferMessage(BaseModel):
    message: str


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def current(user_id: str) -> Attendee:
    try:
        return attendees[user_id]
    except KeyError:
        raise HTTPException(404, "Account unavailable") from None


@app.post("/accounts")
def open_account(body: NewAccount, x_user_id: str = Header(...)):
    if x_user_id in attendees:
        raise HTTPException(409, "Account unavailable")
    record = Attendee(
        next(sequence), body.name, body.company,
        body.dietary_needs, body.email,
    )
    attendees[x_user_id] = record
    events.info("registration completed")
    return record.details()


@app.get("/accounts/me")
def account(x_user_id: str = Header(...)):
    record = current(x_user_id)
    events.info("registration retrieved")
    return record.details()


@app.get("/badges/me")
def printed_badge(x_user_id: str = Header(...)):
    record = current(x_user_id)
    events.info("badge prepared")
    return {
        "account_id": record.badge_id,
        "name": record.name,
        "company": record.company,
    }


@app.patch("/accounts/me/offers")
def set_offers(body: OfferChoice, x_user_id: str = Header(...)):
    record = current(x_user_id)
    record.offers_enabled = body.offers_enabled
    events.info("offer choice updated")
    return {
        "account_id": record.badge_id,
        "offers_enabled": record.offers_enabled,
    }


@app.post("/admin/offers")
def send_offers(body: OfferMessage):
    recipients = tuple(
        attendee.email for attendee in attendees.values()
        if attendee.offers_enabled
    )
    for address in recipients:
        send_email(address, "Exhibitor offers", body.message)
    events.info("campaign completed")
    return {"sent": len(recipients)}


@app.delete("/accounts/me")
def close_account(x_user_id: str = Header(...)):
    current(x_user_id)
    attendees.pop(x_user_id)
    events.info("registration removed")
    return {"deleted": True}
