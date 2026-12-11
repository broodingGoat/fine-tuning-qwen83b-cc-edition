import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
applications = {}
numbers = itertools.count(1)


class NewApplication(BaseModel):
    name: StrictStr
    email: StrictStr
    income: StrictInt
    prior_addresses: list[StrictStr]
    contact_phone: StrictStr
    preferred_city: StrictStr


class ChoiceChange(BaseModel):
    partner_offers: StrictBool | None = None
    listing_updates: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def invalid_json(request, error):
    return JSONResponse({"error": "invalid input"}, status_code=400)


def owned(ident, caller):
    item = applications.get(ident)
    if not item or item["owner"] != caller:
        raise HTTPException(404, "application not found")
    return item


def projection(item, keys):
    return {key: item[key] for key in keys}


@app.post("/applications", status_code=201)
def add_application(body: NewApplication, x_user_id: str = Header(...)):
    if body.preferred_city not in {"Austin", "Denver"}:
        return JSONResponse(
            {"error": "preferred_city must be one of: Austin, Denver"},
            status_code=400,
        )
    ident = next(numbers)
    item = body.model_dump()
    item.update(
        application_id=ident,
        owner=x_user_id,
        status="draft",
        partner_offers=None,
        listing_updates=None,
        deliveries=[],
    )
    applications[ident] = item
    logger.info("created application %d", ident)
    return {"application_id": ident}


@app.get("/applications/{application_id}")
def summary(application_id: int, x_user_id: str = Header(...)):
    item = owned(application_id, x_user_id)
    return projection(
        item,
        (
            "application_id", "name", "preferred_city", "status",
            "partner_offers", "listing_updates",
        ),
    )


@app.patch("/applications/{application_id}/choices")
def change_choices(
    application_id: int, body: ChoiceChange, x_user_id: str = Header(...)
):
    item = owned(application_id, x_user_id)
    patch = body.model_dump(exclude_unset=True)
    if not patch or any(v is None for v in patch.values()):
        return JSONResponse({"error": "invalid choices"}, status_code=400)
    item.update(patch)
    logger.info("changed choices for application %d", application_id)
    return projection(
        item, ("application_id", "partner_offers", "listing_updates")
    )


@app.post("/applications/{application_id}/confirm")
def confirm_application(application_id: int, x_user_id: str = Header(...)):
    item = owned(application_id, x_user_id)
    if item["status"] != "draft":
        return JSONResponse({"error": "already confirmed"}, status_code=409)
    item["status"] = "confirmed"
    logger.info("confirmed application %d", application_id)
    return projection(item, ("application_id", "status"))


def deliver(item, service, destination):
    item["deliveries"].append({"service": service, "destination": destination})


@app.post("/admin/send-offers")
def dispatch():
    counts = {"emails_sent": 0, "partner_shares": 0}
    for item in applications.values():
        if item["status"] != "confirmed":
            continue
        if item["listing_updates"] is True:
            integrations.send_email(
                item["email"],
                "Rental listing updates",
                "New apartment listings in " + item["preferred_city"] + ".",
            )
            counts["emails_sent"] += 1
            deliver(item, "email", "listing-updates")
        if item["partner_offers"] is True:
            lead = projection(
                item, ("application_id", "email", "preferred_city")
            )
            integrations.share_with_partner("rental-perks", lead)
            counts["partner_shares"] += 1
            deliver(item, "partner", "rental-perks")
    logger.info("offer dispatch completed")
    return counts


@app.get("/applications/{application_id}/data")
def application_data(application_id: int, x_user_id: str = Header(...)):
    item = owned(application_id, x_user_id)
    return projection(
        item,
        (
            "application_id", "name", "email", "income",
            "prior_addresses", "contact_phone", "preferred_city",
            "status", "partner_offers", "listing_updates", "deliveries",
        ),
    )
