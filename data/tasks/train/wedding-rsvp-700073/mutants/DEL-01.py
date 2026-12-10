import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
numbers = count(1)
rsvps = {}


class RSVPInput(BaseModel):
    guest_name: str
    dietary_needs: str
    mailing_address: str
    reminder_phone: str
    offer_email: str
    offers_opt_in: bool = False


class OfferChoice(BaseModel):
    offers_opt_in: bool


def owned(rsvp_id, user_id):
    row = rsvps.get(rsvp_id)
    if not user_id or row is None or row["owner_user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return row


@app.post("/rsvps")
def create_rsvp(body: RSVPInput, x_user_id: str = Header(...)):
    rsvp_id = next(numbers)
    rsvps[rsvp_id] = {
        "rsvp_id": rsvp_id,
        "owner_user_id": x_user_id,
        **body.model_dump(),
    }
    integrations.track("rsvp_created", {"rsvp_id": rsvp_id})
    log.info("rsvp_created id=%s", rsvp_id)
    return {"rsvp_id": rsvp_id}


@app.get("/rsvps/{rsvp_id}")
def read_rsvp(rsvp_id: int, x_user_id: str = Header(...)):
    row = owned(rsvp_id, x_user_id)
    return {key: value for key, value in row.items() if key != "owner_user_id"}


@app.get("/rsvps/{rsvp_id}/offers")
def read_offers(rsvp_id: int, x_user_id: str = Header(...)):
    return {"offers_opt_in": owned(rsvp_id, x_user_id)["offers_opt_in"]}


@app.put("/rsvps/{rsvp_id}/offers")
def update_offers(rsvp_id: int, body: OfferChoice, x_user_id: str = Header(...)):
    owned(rsvp_id, x_user_id)["offers_opt_in"] = body.offers_opt_in
    log.info("offer_preference_changed id=%s", rsvp_id)
    return {"offers_opt_in": body.offers_opt_in}


@app.delete("/rsvps/{rsvp_id}")
def delete_rsvp(rsvp_id: int, x_user_id: str = Header(...)):
    owned(rsvp_id, x_user_id)
    # Remove the active entry, but retain its original row for an old export job.
    archived_rsvps[rsvp_id] = rsvps.pop(rsvp_id)
    log.info("rsvp_deleted id=%s", rsvp_id)
    return {"deleted": True}


archived_rsvps = {}


@app.get("/admin/export-rsvps")
def export_rsvps():
    return {"rows": list(rsvps.values()) + list(archived_rsvps.values())}


@app.post("/admin/send-reminders")
def send_reminders():
    for row in rsvps.values():
        integrations.send_sms(row["reminder_phone"], "Wedding RSVP reminder")
    log.info("reminder_run count=%s", len(rsvps))
    return {"sent": len(rsvps)}


@app.post("/admin/send-offers")
def send_offers():
    selected = [row for row in rsvps.values() if row["offers_opt_in"]]
    for row in selected:
        integrations.send_email(
            row["offer_email"], "Wedding offers", "Wedding offers are available."
        )
    log.info("offer_run count=%s", len(selected))
    return {"sent": len(selected)}
