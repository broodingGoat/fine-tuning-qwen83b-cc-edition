import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


class ProfileFields(BaseModel):
    full_name: str
    street_address: str
    city: str
    occupation: str
    income_source: str
    tax_residency: str
    contact_email: str
    callback_phone: str


class Changes(BaseModel):
    full_name: Optional[str] = None
    street_address: Optional[str] = None
    city: Optional[str] = None
    occupation: Optional[str] = None
    income_source: Optional[str] = None
    tax_residency: Optional[str] = None
    contact_email: Optional[str] = None
    callback_phone: Optional[str] = None


def owned(record_id: int, user: str):
    row = records.get(record_id)
    if row is None or row["owner"] != user:
        raise HTTPException(404, "Request not found")
    return row


@app.post("/profile-updates")
def create(profile: ProfileFields, user: str = Header(alias="X-User-Id")):
    global next_id
    record_id = next_id
    next_id += 1
    records[record_id] = {"owner": user, "status": "draft", **profile.model_dump()}
    log.info("profile update created id=%s", record_id)
    return {"id": record_id, "status": "draft"}


@app.get("/profile-updates")
def list_updates(user: str = Header(alias="X-User-Id")):
    return [
        {
            "id": key,
            "full_name": row["full_name"],
            "city": row["city"],
            "status": row["status"],
        }
        for key, row in records.items()
        if row["owner"] == user
    ]


@app.get("/profile-updates/{id}")
def view(id: int, user: str = Header(alias="X-User-Id")):
    row = owned(id, user)
    return {
        "id": id,
        "status": row["status"],
        **{field: row[field] for field in ProfileFields.model_fields},
    }


@app.patch("/profile-updates/{id}")
def edit(id: int, changes: Changes, user: str = Header(alias="X-User-Id")):
    row = owned(id, user)
    row.update(changes.model_dump(exclude_unset=True))
    log.info("profile update edited id=%s", id)
    return {"id": id, "status": row["status"]}


@app.post("/profile-updates/{id}/submit")
def submit(id: int, user: str = Header(alias="X-User-Id")):
    row = records.get(id)
    if row is None:
        raise HTTPException(404, "Request not found")
    row["status"] = "submitted"
    log.info("profile update submitted id=%s", id)
    return {"id": id, "status": row["status"]}


@app.delete("/profile-updates/{id}")
def remove(id: int, user: str = Header(alias="X-User-Id")):
    owned(id, user)
    del records[id]
    log.info("profile update removed id=%s", id)
    return {"deleted": True}
