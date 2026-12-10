import logging
from collections import defaultdict

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import track

app = FastAPI()
log = logging.getLogger("app")


class CameraEvent(BaseModel):
    property_address: str
    resident_names: list[str]
    camera_label: str
    occurred_at: str
    event_kind: str
    footage_ref: str
    incident_notes: str
    resident_contact_email: str
    contact_phone: str


class Choice(BaseModel):
    analytics_enabled: bool


class MemoryStore:
    def __init__(self):
        self.next_id = 1
        self.by_user = defaultdict(dict)
        self.choices = {}

    def insert(self, user, body):
        number = self.next_id
        self.next_id += 1
        self.by_user[user][number] = body.model_dump()
        return number

    def find(self, user, number):
        item = self.by_user[user].get(number)
        if item is None:
            raise HTTPException(404, "Event not found")
        return item

    def summary(self, user, camera):
        counts = {}
        for item in self.by_user[user].values():
            if item["camera_label"] == camera:
                kind = item["event_kind"]
                counts[kind] = counts.get(kind, 0) + 1
        return counts


store = MemoryStore()


@app.post("/events", status_code=201)
def create_event(payload: CameraEvent, x_user_id: str = Header(...)):
    number = store.insert(x_user_id, payload)
    log.info("created camera event %d", number)
    return {"event_id": number}


@app.get("/events/{event_id}")
def read_event(event_id: int, x_user_id: str = Header(...)):
    item = store.find(x_user_id, event_id)
    log.info("read camera event %d", event_id)
    return dict(event_id=event_id, **item)


@app.get("/events/{event_id}/aggregate")
def aggregate(event_id: int, x_user_id: str = Header(...)):
    camera = store.find(x_user_id, event_id)["camera_label"]
    counts = store.summary(x_user_id, camera)
    total = sum(counts.values())
    if store.choices.get(x_user_id, False):
        track("camera_aggregate_viewed", {"event_count": total})
    log.info("aggregated camera event %d", event_id)
    return {"camera_label": camera, "event_count": total, "by_kind": counts}


@app.get("/preferences")
def read_choice(x_user_id: str = Header(...)):
    return {"analytics_enabled": store.choices.get(x_user_id)}


@app.put("/preferences")
def save_choice(payload: Choice, x_user_id: str = Header(...)):
    store.choices[x_user_id] = payload.analytics_enabled
    log.info("updated analytics choice")
    return {"analytics_enabled": payload.analytics_enabled}
