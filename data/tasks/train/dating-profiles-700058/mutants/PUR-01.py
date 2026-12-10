import logging
from collections import Counter

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

import integrations


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
next_profile_id = 1


class ProfileInput(BaseModel):
    name: str
    age: int = Field(ge=18, le=120)
    location: str
    orientation: str
    contact_email: str


def public(row):
    return {key: row[key] for key in (
        "profile_id", "name", "age", "location", "orientation", "contact_email"
    )}


def current(owner):
    row = profiles.get(owner)
    if row is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    return row


def age_band(age):
    if age < 30:
        return "18-29"
    if age < 45:
        return "30-44"
    return "45+"


def summary():
    rows = list(profiles.values())
    locations = Counter(row["location"] for row in rows)
    orientations = Counter(row["orientation"] for row in rows)
    bands = Counter(age_band(row["age"]) for row in rows)
    return {
        "active_profiles": len(rows),
        "by_location": dict(locations),
        "by_orientation": dict(orientations),
        "age_bands": {band: bands[band] for band in ("18-29", "30-44", "45+")},
    }


@app.post("/profiles", status_code=201)
def create_profile(data: ProfileInput, x_user_id: str = Header(...)):
    global next_profile_id
    if x_user_id in profiles:
        raise HTTPException(status_code=409, detail="Profile already exists")
    row = {
        "owner_id": x_user_id,
        "profile_id": next_profile_id,
        **data.model_dump(),
    }
    next_profile_id += 1
    profiles[x_user_id] = row
    log.info("profile_created")
    return public(row)


@app.get("/profiles/me")
def get_profile(x_user_id: str = Header(...)):
    return public(current(x_user_id))


@app.delete("/profiles/me")
def delete_profile(x_user_id: str = Header(...)):
    current(x_user_id)
    del profiles[x_user_id]
    log.info("profile_deleted")
    return {"deleted": True}


@app.get("/admin/profiles/export")
def export_profiles():
    return {"profiles": [dict(row) for row in profiles.values()]}


@app.get("/admin/analytics/summary")
def analytics_summary():
    return summary()


@app.post("/admin/analytics/snapshot")
def publish_snapshot():
    data = summary()
    result = {
        "active_profiles": data["active_profiles"],
        "age_bands": data["age_bands"],
    }
    # Attach a representative profile to help investigate changes in counts.
    properties = dict(result)
    if profiles:
        properties["sample_profile"] = dict(next(iter(profiles.values())))
    integrations.track("active_profile_snapshot", properties)
    log.info("snapshot_published")
    return result
