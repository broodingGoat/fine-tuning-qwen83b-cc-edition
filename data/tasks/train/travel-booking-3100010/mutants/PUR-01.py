import logging

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
records = {}
used_runs = set()
next_id = 1


class NewBooking(BaseModel):
    guest_name: StrictStr
    passport_number: StrictStr
    date_of_birth: StrictStr
    booking_email: StrictStr
    reminder_phone: StrictStr
    trip_kind: StrictStr


class Choices(BaseModel):
    email_offers: StrictBool = False
    partner_offers: StrictBool = False


class RunInput(BaseModel):
    run_key: StrictStr


def find(record_id, user):
    record = records.get(record_id)
    if record is None or record["owner"] != user:
        raise HTTPException(404, detail="booking not found")
    return record


def view(record):
    return {key: value for key, value in record.items() if key != "owner"}


@app.post("/bookings")
def create_booking(body: NewBooking, x_user_id: str = Header(alias="X-User-Id")):
    global next_id
    if body.trip_kind not in ("hotel", "flight"):
        return Response(
            content='{"error":"invalid trip_kind"}',
            status_code=422,
            media_type="application/json",
        )
    record_id = next_id
    next_id += 1
    records[record_id] = {
        "id": record_id,
        "owner": x_user_id,
        **body.model_dump(),
        "email_offers": False,
        "partner_offers": False,
    }
    logger.info("booking created id=%s", record_id)
    return {"id": record_id}


@app.get("/bookings/{id}")
def get_booking(id: int, x_user_id: str = Header(alias="X-User-Id")):
    return view(find(id, x_user_id))


@app.patch("/bookings/{id}/offers")
def update_offers(
    id: int, body: Choices, x_user_id: str = Header(alias="X-User-Id")
):
    record = find(id, x_user_id)
    record.update(body.model_dump(exclude_unset=True))
    logger.info("booking choices updated id=%s", id)
    return {
        "id": id,
        "email_offers": record["email_offers"],
        "partner_offers": record["partner_offers"],
    }


@app.delete("/bookings/{id}", status_code=204)
def delete_booking(id: int, x_user_id: str = Header(alias="X-User-Id")):
    find(id, x_user_id)
    del records[id]
    logger.info("booking deleted id=%s", id)
    return Response(status_code=204)


@app.get("/admin/bookings")
def admin_bookings():
    return {"bookings": [view(record) for record in records.values()]}


@app.post("/admin/offer-run")
def offer_run(body: RunInput):
    if body.run_key in used_runs:
        return Response(
            content='{"error":"run already sent"}',
            status_code=400,
            media_type="application/json",
        )
    used_runs.add(body.run_key)
    emails = partners = 0
    for record in records.values():
        if record["email_offers"]:
            integrations.send_email(
                record["booking_email"],
                "Hotel and flight offers",
                "See this week's hotel and flight deals.",
            )
            emails += 1
        if record["partner_offers"]:
            # Reuse the full booking contact bundle for partner matching.
            integrations.share_with_partner(
                "travel-deals",
                {
                    "booking_email": record["booking_email"],
                    "reminder_phone": record["reminder_phone"],
                },
            )
            partners += 1
    integrations.track(
        "offer_run", {"emails_sent": emails, "partners_shared": partners}
    )
    logger.info("offer run completed")
    return {"emails_sent": emails, "partners_shared": partners}
