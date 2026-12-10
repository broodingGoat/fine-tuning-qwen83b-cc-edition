import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
numbers = count(1)
records = {}
previews = {}
history = {}


class ApplicationInput(BaseModel):
    name: str
    email: str
    resume_text: str
    company: str
    position: str


class ApplicationPatch(BaseModel):
    name: str | None = None
    email: str | None = None
    resume_text: str | None = None
    company: str | None = None
    position: str | None = None


def owned(application_id, owner):
    record = records.get(application_id)
    if record is None or record["owner"] != owner:
        raise HTTPException(404, "Application not found")
    return record


def public(record):
    return {key: record[key] for key in
            ("id", "name", "email", "resume_text", "company", "position")}


def preview_of(record):
    return {key: record[key] for key in ("id", "name", "company", "position")}


@app.post("/applications")
def create(body: ApplicationInput, x_user_id: str = Header(...)):
    application_id = next(numbers)
    record = {"id": application_id, "owner": x_user_id, **body.model_dump()}
    records[application_id] = record
    log.info("application created id=%s", application_id)
    return preview_of(record)


@app.get("/applications/{application_id}")
def read(application_id: int, x_user_id: str = Header(...)):
    return public(owned(application_id, x_user_id))


@app.patch("/applications/{application_id}")
def edit(application_id: int, body: ApplicationPatch, x_user_id: str = Header(...)):
    record = owned(application_id, x_user_id)
    record.update(body.model_dump(exclude_unset=True, exclude_none=True))
    previews.pop(application_id, None)
    log.info("application updated id=%s", application_id)
    return public(record)


@app.delete("/applications/{application_id}")
def remove(application_id: int, x_user_id: str = Header(...)):
    owned(application_id, x_user_id)
    del records[application_id]
    previews.pop(application_id, None)
    history.pop(application_id, None)
    log.info("application deleted id=%s", application_id)
    return {"deleted": True}


@app.get("/applications/{application_id}/preview")
def preview(application_id: int, x_user_id: str = Header(...)):
    record = records.get(application_id)
    if record is None:
        raise HTTPException(404, "Application not found")
    if application_id not in previews:
        previews[application_id] = preview_of(record)
        integrations.track("preview_generated", {"application_id": application_id})
        history.setdefault(application_id, []).append({
            "application_id": application_id,
            "service": "analytics",
            "event": "preview_generated",
        })
        log.info("preview generated id=%s", application_id)
    else:
        log.info("preview cache hit id=%s", application_id)
    return previews[application_id]


@app.get("/me/data")
def my_data(x_user_id: str = Header(...)):
    ids = [key for key, record in records.items() if record["owner"] == x_user_id]
    return {
        "applications": [public(records[key]) for key in ids],
        "cached_previews": [
            {"application_id": key, **{field: previews[key][field]
                                      for field in ("name", "company", "position")}}
            for key in ids if key in previews
        ],
        "service_history": [entry for key in ids for entry in history.get(key, [])],
    }
