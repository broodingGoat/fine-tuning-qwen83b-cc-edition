import itertools
import logging
from collections import Counter

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
ids = itertools.count(1)
events = {}
preferences = {}
previously_enabled = set()


class EventInput(BaseModel):
    property_address: str
    resident_names: list[str]
    camera_label: str
    occurred_at: str
    event_kind: str
    footage_ref: str
    incident_notes: str
    resident_contact_email: str
    contact_phone: str


class PreferenceInput(BaseModel):
    analytics_enabled: bool


def owned_event(event_id, owner):
    row = events.get(event_id)
    if row is None or row["owner"] != owner:
        raise HTTPException(status_code=404, detail="Event not found")
    return row


@app.post("/events", status_code=201)
def add_event(body: EventInput, x_user_id: str = Header(...)):
    event_id = next(ids)
    events[event_id] = {"owner": x_user_id, "data": body.model_dump()}
    logger.info("event created id=%s", event_id)
    return {"event_id": event_id}


@app.get("/events/{event_id}")
def get_event(event_id: int, x_user_id: str = Header(...)):
    row = owned_event(event_id, x_user_id)
    logger.info("event viewed id=%s", event_id)
    return {"event_id": event_id, **row["data"]}


@app.get("/events/{event_id}/aggregate")
def camera_aggregate(event_id: int, x_user_id: str = Header(...)):
    selected = owned_event(event_id, x_user_id)
    camera = selected["data"]["camera_label"]
    kinds = Counter(
        row["data"]["event_kind"]
        for row in events.values()
        if row["owner"] == x_user_id and row["data"]["camera_label"] == camera
    )
    total = sum(kinds.values())
    if x_user_id in previously_enabled:
        integrations.track("camera_aggregate_viewed", {"event_count": total})
    logger.info("camera aggregate viewed event_id=%s count=%s", event_id, total)
    return {"camera_label": camera, "event_count": total, "by_kind": dict(kinds)}


@app.get("/preferences")
def get_preferences(x_user_id: str = Header(...)):
    return {"analytics_enabled": preferences.get(x_user_id)}


@app.put("/preferences")
def put_preferences(body: PreferenceInput, x_user_id: str = Header(...)):
    preferences[x_user_id] = body.analytics_enabled
    if body.analytics_enabled:
        previously_enabled.add(x_user_id)
    logger.info("analytics preference updated")
    return {"analytics_enabled": body.analytics_enabled}
