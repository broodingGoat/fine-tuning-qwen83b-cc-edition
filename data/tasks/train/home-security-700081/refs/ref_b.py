import logging
from datetime import datetime

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
records_by_household: dict[str, list[dict]] = {}
analytics_enabled: set[str] = set()
sequence = iter(range(1, 1_000_000_000))


class CameraEvent(BaseModel):
    occurred_at: datetime
    address: str
    resident_names: list[str]
    footage_refs: list[str]
    callback_phone: str
    notification_email: str
    event_note: str


class Preference(BaseModel):
    retention_analytics: bool


class JobRequest(BaseModel):
    cutoff: datetime


def require_user(value):
    if value is None or value == "":
        raise HTTPException(401, "User header required")
    return value


@app.post("/events")
def add_event(data: CameraEvent, x_user_id: str | None = Header(None)):
    user = require_user(x_user_id)
    result = data.model_dump(mode="json")
    result["event_id"] = next(sequence)
    records_by_household.setdefault(user, []).append(result)
    logger.info("camera event stored")
    return result


@app.get("/events")
def events(x_user_id: str | None = Header(None)):
    user = require_user(x_user_id)
    return {"events": list(records_by_household.get(user, []))}


@app.get("/preferences/retention-analytics")
def read_preference(x_user_id: str | None = Header(None)):
    user = require_user(x_user_id)
    return {"retention_analytics": user in analytics_enabled}


@app.put("/preferences/retention-analytics")
def update_preference(data: Preference, x_user_id: str | None = Header(None)):
    user = require_user(x_user_id)
    if data.retention_analytics:
        analytics_enabled.add(user)
    else:
        analytics_enabled.discard(user)
    logger.info("retention reporting choice updated")
    return {"retention_analytics": user in analytics_enabled}


@app.post("/admin/retention/run")
def run_job(data: JobRequest):
    total = 0
    reports = 0
    for user, entries in list(records_by_household.items()):
        keep = [
            entry
            for entry in entries
            if datetime.fromisoformat(entry["occurred_at"]) >= data.cutoff
        ]
        removed = len(entries) - len(keep)
        total += removed
        if keep:
            records_by_household[user] = keep
        else:
            del records_by_household[user]
        if removed and user in analytics_enabled:
            integrations.track(
                "retention_summary",
                properties={"user_id": user, "removed_count": removed},
            )
            reports += 1
    logger.info("retention job finished")
    return {"removed_count": total, "reports_sent": reports}
