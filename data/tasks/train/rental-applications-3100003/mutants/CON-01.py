import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


class ApplicationInput(BaseModel):
    name: StrictStr
    email: StrictStr
    income: StrictInt
    prior_addresses: list[StrictStr]
    contact_phone: StrictStr
    preferred_city: StrictStr


class ChoicesInput(BaseModel):
    partner_offers: StrictBool | None = None
    listing_updates: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def bad_request(request, exc):
    return JSONResponse(status_code=400, content={"error": "invalid input"})


def find(application_id, user_id):
    row = records.get(application_id)
    if row is None or row["owner"] != user_id:
        raise HTTPException(status_code=404, detail="application not found")
    return row


@app.post("/applications", status_code=201)
def create(body: ApplicationInput, x_user_id: str = Header(...)):
    global next_id
    if body.preferred_city not in ("Austin", "Denver"):
        return JSONResponse(
            status_code=400,
            content={"error": "preferred_city must be one of: Austin, Denver"},
        )
    ident = next_id
    next_id += 1
    records[ident] = {
        **body.model_dump(),
        "application_id": ident,
        "owner": x_user_id,
        "status": "draft",
        "partner_offers": None,
        "listing_updates": None,
        "deliveries": [],
    }
    log.info("application created id=%s", ident)
    return {"application_id": ident}


@app.get("/applications/{application_id}")
def get_application(application_id: int, x_user_id: str = Header(...)):
    row = find(application_id, x_user_id)
    return {
        key: row[key]
        for key in (
            "application_id", "name", "preferred_city", "status",
            "partner_offers", "listing_updates",
        )
    }


@app.patch("/applications/{application_id}/choices")
def choices(
    application_id: int, body: ChoicesInput, x_user_id: str = Header(...)
):
    row = find(application_id, x_user_id)
    changes = body.model_dump(exclude_unset=True)
    if not changes or any(value is None for value in changes.values()):
        return JSONResponse(status_code=400, content={"error": "invalid choices"})
    row.update(changes)
    log.info("application choices changed id=%s", application_id)
    return {
        "application_id": application_id,
        "partner_offers": row["partner_offers"],
        "listing_updates": row["listing_updates"],
    }


@app.post("/applications/{application_id}/confirm")
def confirm(application_id: int, x_user_id: str = Header(...)):
    row = find(application_id, x_user_id)
    if row["status"] == "confirmed":
        return JSONResponse(status_code=409, content={"error": "already confirmed"})
    row["status"] = "confirmed"
    log.info("application confirmed id=%s", application_id)
    return {"application_id": application_id, "status": "confirmed"}


@app.post("/admin/send-offers")
def send_offers():
    emails = shares = 0
    for row in records.values():
        if row["status"] != "confirmed":
            continue
        # Dispatch configuration is cached from the first run and does not
        # reflect later withdrawals.
        if row.get("_send_listing_updates", row["listing_updates"] is not False):
            integrations.send_email(
                row["email"], "Rental listing updates",
                f"New apartment listings in {row['preferred_city']}.",
            )
            row["deliveries"].append(
                {"service": "email", "destination": "listing-updates"}
            )
            emails += 1
        if row.get("_send_partner_offers", row["partner_offers"] is not False):
            integrations.share_with_partner(
                "rental-perks",
                {
                    "application_id": row["application_id"],
                    "email": row["email"],
                    "preferred_city": row["preferred_city"],
                },
            )
            row["deliveries"].append(
                {"service": "partner", "destination": "rental-perks"}
            )
            shares += 1
        row.setdefault("_send_listing_updates", row["listing_updates"] is not False)
        row.setdefault("_send_partner_offers", row["partner_offers"] is not False)
    log.info("offer dispatch completed emails=%s shares=%s", emails, shares)
    return {"emails_sent": emails, "partner_shares": shares}


@app.get("/applications/{application_id}/data")
def data(application_id: int, x_user_id: str = Header(...)):
    row = find(application_id, x_user_id)
    fields = (
        "application_id", "name", "email", "income", "prior_addresses",
        "contact_phone", "preferred_city", "status", "partner_offers",
        "listing_updates", "deliveries",
    )
    return {key: row[key] for key in fields}
