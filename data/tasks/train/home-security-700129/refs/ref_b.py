import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")


class CameraEvent(BaseModel):
    event_id: str
    user_id: str
    address: str
    resident_names: list[str]
    footage_refs: list[str]
    alert_phone: str
    occurred_at: str


class Batch(BaseModel):
    events: list[CameraEvent]


class Choice(BaseModel):
    installer_offers: bool


@dataclass
class Store:
    by_id: dict
    offers_by_user: dict

    def for_resident(self, event_id, user_id):
        if not user_id:
            raise HTTPException(401, "User header required")
        item = self.by_id.get(event_id)
        if item is None or item["user_id"] != user_id:
            raise HTTPException(404, "Event not found")
        return item

    def choice(self, user_id):
        if not user_id:
            raise HTTPException(401, "User header required")
        return self.offers_by_user.get(user_id, False)


store = Store({}, {})


@app.post("/admin/import")
def upload(batch: Batch):
    identifiers = []
    for entry in batch.events:
        data = entry.model_dump()
        store.by_id[data["event_id"]] = data
        identifiers.append(data["event_id"])
    integrations.track("camera_events_imported", {"count": len(identifiers)})
    logger.info("Camera import completed: %d entries", len(identifiers))
    return {"imported": len(identifiers), "event_ids": identifiers}


@app.get("/events/{event_id}")
def timeline_entry(event_id: str, x_user_id: str | None = Header(default=None)):
    item = store.for_resident(event_id, x_user_id)
    visible = ("event_id", "address", "resident_names", "footage_refs", "occurred_at")
    return {key: item[key] for key in visible}


@app.get("/preferences")
def read_choice(x_user_id: str | None = Header(default=None)):
    return {"installer_offers": store.choice(x_user_id)}


@app.put("/preferences")
def change_choice(value: Choice, x_user_id: str | None = Header(default=None)):
    store.choice(x_user_id)
    store.offers_by_user[x_user_id] = value.installer_offers
    logger.info("Installer-offers choice updated")
    return {"installer_offers": value.installer_offers}


@app.post("/events/{event_id}/dispatch")
def send_event(event_id: str, x_user_id: str | None = Header(default=None)):
    item = store.for_resident(event_id, x_user_id)
    integrations.send_sms(
        item["alert_phone"], "Camera event ready: " + item["event_id"]
    )
    requested = store.choice(x_user_id)
    if requested:
        offer_details = {
            "address": item["address"],
            "resident_names": item["resident_names"],
        }
        integrations.share_with_partner("installer", offer_details)
    logger.info("Camera dispatch completed for event %s", event_id)
    return {
        "event_id": event_id,
        "alert_sent": True,
        "offer_sent": requested,
    }
