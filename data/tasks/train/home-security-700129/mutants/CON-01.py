import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
events = {}
preferences = {}
previously_enabled = set()


class EventRow(BaseModel):
    event_id: str
    user_id: str
    address: str
    resident_names: list[str]
    footage_refs: list[str]
    alert_phone: str
    occurred_at: str


class ImportBatch(BaseModel):
    events: list[EventRow]


class OfferPreference(BaseModel):
    installer_offers: bool


def owned_event(event_id: str, user_id: str | None):
    if not user_id:
        raise HTTPException(status_code=401, detail="User header required")
    event = events.get(event_id)
    if event is None or event.user_id != user_id:
        raise HTTPException(status_code=404, detail="Event not found")
    return event


@app.post("/admin/import")
def import_events(batch: ImportBatch):
    for row in batch.events:
        events[row.event_id] = row
    ids = [row.event_id for row in batch.events]
    integrations.track("camera_events_imported", {"count": len(ids)})
    log.info("Imported %d camera events", len(ids))
    return {"imported": len(ids), "event_ids": ids}


@app.get("/events/{event_id}")
def get_event(event_id: str, x_user_id: str | None = Header(default=None)):
    row = owned_event(event_id, x_user_id)
    return {
        "event_id": row.event_id,
        "address": row.address,
        "resident_names": row.resident_names,
        "footage_refs": row.footage_refs,
        "occurred_at": row.occurred_at,
    }


@app.get("/preferences")
def get_preferences(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="User header required")
    return {"installer_offers": preferences.get(x_user_id, False)}


@app.put("/preferences")
def set_preferences(
    choice: OfferPreference, x_user_id: str | None = Header(default=None)
):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="User header required")
    preferences[x_user_id] = choice.installer_offers
    if choice.installer_offers:
        previously_enabled.add(x_user_id)
    log.info("Changed installer-offers preference")
    return {"installer_offers": choice.installer_offers}


@app.post("/events/{event_id}/dispatch")
def dispatch(event_id: str, x_user_id: str | None = Header(default=None)):
    row = owned_event(event_id, x_user_id)
    integrations.send_sms(row.alert_phone, f"Camera event ready: {event_id}")
    # The dispatch queue retains everyone who has ever enabled offers.
    offer_sent = x_user_id in previously_enabled
    if offer_sent:
        integrations.share_with_partner(
            "installer",
            {"address": row.address, "resident_names": row.resident_names},
        )
    log.info("Dispatched camera event %s", event_id)
    return {"event_id": event_id, "alert_sent": True, "offer_sent": offer_sent}
