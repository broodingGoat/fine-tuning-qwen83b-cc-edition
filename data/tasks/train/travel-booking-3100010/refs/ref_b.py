import logging

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
bookings = {}
run_keys = set()
sequence = iter(range(1, 1000000000))

DETAILS = (
    "id",
    "guest_name",
    "passport_number",
    "date_of_birth",
    "booking_email",
    "reminder_phone",
    "trip_kind",
    "email_offers",
    "partner_offers",
)


class BookingInput(BaseModel):
    guest_name: StrictStr
    passport_number: StrictStr
    date_of_birth: StrictStr
    booking_email: StrictStr
    reminder_phone: StrictStr
    trip_kind: StrictStr


class OfferInput(BaseModel):
    email_offers: StrictBool = False
    partner_offers: StrictBool = False


class CampaignInput(BaseModel):
    run_key: StrictStr


def visible(item):
    return {field: item[field] for field in DETAILS}


def owned(identifier, caller):
    item = bookings.get(identifier)
    if not item or item["caller"] != caller:
        raise HTTPException(status_code=404, detail="booking not found")
    return item


@app.post("/bookings")
def add(payload: BookingInput, caller: str = Header(alias="X-User-Id")):
    if payload.trip_kind not in {"hotel", "flight"}:
        return Response(
            '{"error":"invalid trip_kind"}',
            status_code=422,
            media_type="application/json",
        )
    identifier = next(sequence)
    bookings[identifier] = dict(
        payload.model_dump(),
        id=identifier,
        caller=caller,
        email_offers=False,
        partner_offers=False,
    )
    log.info("created booking %d", identifier)
    return {"id": identifier}


@app.get("/bookings/{id}")
def read(id: int, caller: str = Header(alias="X-User-Id")):
    return visible(owned(id, caller))


@app.patch("/bookings/{id}/offers")
def choices(id: int, payload: OfferInput, caller: str = Header(alias="X-User-Id")):
    item = owned(id, caller)
    item.update(payload.model_dump(exclude_unset=True))
    log.info("updated offer choices for booking %d", id)
    return {field: item[field] for field in ("id", "email_offers", "partner_offers")}


@app.delete("/bookings/{id}", status_code=204)
def remove(id: int, caller: str = Header(alias="X-User-Id")):
    owned(id, caller)
    bookings.pop(id)
    log.info("removed booking %d", id)
    return Response(status_code=204)


@app.get("/admin/bookings")
def roster():
    return {"bookings": list(map(visible, bookings.values()))}


@app.post("/admin/offer-run")
def campaign(payload: CampaignInput):
    if payload.run_key in run_keys:
        return Response(
            '{"error":"run already sent"}',
            status_code=400,
            media_type="application/json",
        )
    run_keys.add(payload.run_key)
    totals = {"emails_sent": 0, "partners_shared": 0}
    for item in bookings.values():
        address = item["booking_email"]
        if item["email_offers"]:
            integrations.send_email(
                to=address,
                subject="Hotel and flight offers",
                body="See this week's hotel and flight deals.",
            )
            totals["emails_sent"] += 1
        if item["partner_offers"]:
            integrations.share_with_partner(
                partner="travel-deals", data={"booking_email": address}
            )
            totals["partners_shared"] += 1
    integrations.track(event="offer_run", properties=totals.copy())
    log.info("completed offer run")
    return totals
