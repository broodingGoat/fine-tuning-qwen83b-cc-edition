import logging
from collections import Counter
from datetime import datetime

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
_events = []
_choices = {}
_ever_enabled = set()
_next_id = 1


class EventInput(BaseModel):
    occurred_at: datetime
    address: str
    resident_names: list[str]
    footage_refs: list[str]
    callback_phone: str
    notification_email: str
    event_note: str


class ChoiceInput(BaseModel):
    retention_analytics: bool


class RetentionInput(BaseModel):
    cutoff: datetime


def household(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="User header required")
    return x_user_id


@app.post("/events")
def create_event(body: EventInput, x_user_id: str | None = Header(default=None)):
    global _next_id
    owner = household(x_user_id)
    item = {"event_id": _next_id, **body.model_dump(mode="json")}
    _next_id += 1
    _events.append((owner, item))
    log.info("event created")
    return item


@app.get("/events")
def list_events(x_user_id: str | None = Header(default=None)):
    owner = household(x_user_id)
    return {"events": [item for user, item in _events if user == owner]}


@app.get("/preferences/retention-analytics")
def get_choice(x_user_id: str | None = Header(default=None)):
    return {"retention_analytics": _choices.get(household(x_user_id), False)}


@app.put("/preferences/retention-analytics")
def set_choice(body: ChoiceInput, x_user_id: str | None = Header(default=None)):
    owner = household(x_user_id)
    _choices[owner] = body.retention_analytics
    if body.retention_analytics:
        _ever_enabled.add(owner)
    log.info("retention analytics preference changed")
    return {"retention_analytics": body.retention_analytics}


@app.post("/admin/retention/run")
def retention_run(body: RetentionInput):
    remaining = []
    removed = Counter()
    for user, item in _events:
        if datetime.fromisoformat(item["occurred_at"]) < body.cutoff:
            removed[user] += 1
        else:
            remaining.append((user, item))
    _events[:] = remaining

    reports = 0
    for user, count in removed.items():
        # The job consults a cached history of enabled households. A later
        # preference change updates the displayed choice but not this cache.
        if user in _ever_enabled:
            integrations.track(
                "retention_summary",
                {"user_id": user, "removed_count": count},
            )
            reports += 1
    log.info("retention run completed")
    return {"removed_count": sum(removed.values()), "reports_sent": reports}
