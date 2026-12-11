import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
numbers = count(1)
contacts = {}
reviews = {}
preferences = {}
disclosures = {}


class Contact(BaseModel):
    contact_email: StrictStr
    review_alert_phone: StrictStr


class NewReview(BaseModel):
    account_number: StrictStr
    counterparty_name: StrictStr
    counterparty_account: StrictStr
    amount_cents: StrictInt
    review_note: StrictStr


class Status(BaseModel):
    status: StrictStr


class Preference(BaseModel):
    partner_offers: StrictBool


class Batch(BaseModel):
    partner: StrictStr


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def own_review(review_id, user_id):
    row = reviews.get(review_id)
    if row is None or row["owner"] != user_id:
        raise HTTPException(404, "review not found")
    return row


def public_review(row):
    return {key: value for key, value in row.items() if key != "owner"}


@app.put("/me/contact")
def set_contact(body: Contact, x_user_id: str = Header()):
    contacts[x_user_id] = body.model_dump()
    log.info("contact updated")
    return contacts[x_user_id]


@app.post("/me/reviews")
def add_review(body: NewReview, x_user_id: str = Header()):
    review_id = next(numbers)
    reviews[review_id] = {
        "id": review_id, "owner": x_user_id, **body.model_dump(), "status": "open"
    }
    log.info("review created")
    return {"id": review_id}


@app.get("/me/reviews/{review_id}")
def get_review(review_id: int, x_user_id: str = Header()):
    return public_review(own_review(review_id, x_user_id))


@app.patch("/me/reviews/{review_id}")
def change_review(review_id: int, body: Status, x_user_id: str = Header()):
    row = own_review(review_id, x_user_id)
    if body.status not in ("open", "resolved"):
        raise HTTPException(400, "status must be one of: open, resolved")
    if row["status"] == "resolved":
        raise HTTPException(400, "review already resolved")
    row["status"] = body.status
    log.info("review status changed")
    return {"id": review_id, "status": row["status"]}


@app.put("/me/preferences")
def set_preference(body: Preference, x_user_id: str = Header()):
    preferences[x_user_id] = body.partner_offers
    log.info("offer preference updated")
    return {"partner_offers": body.partner_offers}


@app.post("/admin/partner-offers")
def send_offers(body: Batch):
    if body.partner not in ("cashback_hub", "merchant_deals"):
        raise HTTPException(
            400, "partner must be one of: cashback_hub, merchant_deals"
        )
    sent = 0
    for user_id, contact in contacts.items():
        # An absent choice or a later withdrawal is mistakenly treated as eligible.
        if preferences.get(user_id) is not True:
            email = contact["contact_email"]
            integrations.share_with_partner(
                body.partner, {"user_id": user_id, "contact_email": email}
            )
            disclosures.setdefault(user_id, []).append({
                "service": "partner", "partner": body.partner, "contact_email": email
            })
            sent += 1
        elif preferences.get(user_id) is True:
            email = contact["contact_email"]
            integrations.share_with_partner(
                body.partner, {"user_id": user_id, "contact_email": email}
            )
            disclosures.setdefault(user_id, []).append({
                "service": "partner", "partner": body.partner, "contact_email": email
            })
            sent += 1
    log.info("partner offer batch completed")
    return {"sent": sent}


@app.get("/me/data")
def my_data(x_user_id: str = Header()):
    return {
        "contact": contacts.get(x_user_id),
        "reviews": [
            public_review(row) for row in reviews.values()
            if row["owner"] == x_user_id
        ],
        "preferences": {"partner_offers": preferences.get(x_user_id)},
        "disclosures": list(disclosures.get(x_user_id, [])),
    }
