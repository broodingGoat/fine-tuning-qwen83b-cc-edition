import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

import integrations


app = FastAPI()
logger = logging.getLogger("app")
directory = []
serial = 0


class NewProfile(BaseModel):
    name: str
    age: int = Field(ge=18, le=120)
    location: str
    orientation: str
    contact_email: str


PROFILE_FIELDS = (
    "profile_id", "name", "age", "location", "orientation", "contact_email"
)


def find(owner_id):
    for index, row in enumerate(directory):
        if row["owner_id"] == owner_id:
            return index
    return None


def require_index(owner_id):
    index = find(owner_id)
    if index is None:
        raise HTTPException(404, "Profile not found")
    return index


def visible(row):
    return {field: row[field] for field in PROFILE_FIELDS}


def measure():
    locations = {}
    orientations = {}
    bands = {"18-29": 0, "30-44": 0, "45+": 0}
    for row in directory:
        location = row["location"]
        orientation = row["orientation"]
        locations[location] = locations.get(location, 0) + 1
        orientations[orientation] = orientations.get(orientation, 0) + 1
        age = row["age"]
        band = "18-29" if age <= 29 else "30-44" if age <= 44 else "45+"
        bands[band] += 1
    return {
        "active_profiles": len(directory),
        "by_location": locations,
        "by_orientation": orientations,
        "age_bands": bands,
    }


@app.post("/profiles", status_code=201)
def register(body: NewProfile, x_user_id: str = Header(...)):
    global serial
    if find(x_user_id) is not None:
        raise HTTPException(409, "Profile already exists")
    serial += 1
    row = body.model_dump()
    row.update(owner_id=x_user_id, profile_id=serial)
    directory.append(row)
    logger.info("profile_created")
    return visible(row)


@app.get("/profiles/me")
def mine(x_user_id: str = Header(...)):
    return visible(directory[require_index(x_user_id)])


@app.delete("/profiles/me")
def unregister(x_user_id: str = Header(...)):
    directory.pop(require_index(x_user_id))
    logger.info("profile_deleted")
    return {"deleted": True}


@app.get("/admin/profiles/export")
def staff_directory():
    return {"profiles": [row.copy() for row in directory]}


@app.get("/admin/analytics/summary")
def get_summary():
    return measure()


@app.post("/admin/analytics/snapshot")
def send_snapshot():
    result = measure()
    payload = {
        "active_profiles": result["active_profiles"],
        "age_bands": result["age_bands"],
    }
    integrations.track(event="active_profile_snapshot", properties=payload)
    logger.info("snapshot_published")
    return payload
