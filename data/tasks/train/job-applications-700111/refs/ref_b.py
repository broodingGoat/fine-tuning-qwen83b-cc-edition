import logging
import uuid

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
store = {}
cache = {}
activity = []


class NewApplication(BaseModel):
    name: str
    email: str
    resume_text: str
    company: str
    position: str


class Changes(BaseModel):
    name: str | None = None
    email: str | None = None
    resume_text: str | None = None
    company: str | None = None
    position: str | None = None


def find(user, application_id):
    entry = store.get(application_id)
    if not entry or entry["user"] != user:
        raise HTTPException(status_code=404, detail="Application not found")
    return entry


def full(entry):
    return {"id": entry["id"], **entry["fields"].copy()}


def short(entry):
    fields = entry["fields"]
    return {
        "id": entry["id"],
        "name": fields["name"],
        "company": fields["company"],
        "position": fields["position"],
    }


@app.post("/applications")
def add(payload: NewApplication, x_user_id: str = Header(...)):
    key = uuid.uuid4().hex
    entry = {"user": x_user_id, "id": key, "fields": payload.model_dump()}
    store[key] = entry
    logger.info("created application %s", key)
    return short(entry)


@app.get("/applications/{application_id}")
def get_application(application_id: str, x_user_id: str = Header(...)):
    return full(find(x_user_id, application_id))


@app.patch("/applications/{application_id}")
def change(application_id: str, payload: Changes, x_user_id: str = Header(...)):
    entry = find(x_user_id, application_id)
    entry["fields"].update(payload.model_dump(exclude_none=True, exclude_unset=True))
    cache.pop(application_id, None)
    logger.info("changed application %s", application_id)
    return full(entry)


@app.delete("/applications/{application_id}")
def delete(application_id: str, x_user_id: str = Header(...)):
    find(x_user_id, application_id)
    store.pop(application_id)
    cache.pop(application_id, None)
    activity[:] = [event for event in activity
                   if event["application_id"] != application_id]
    logger.info("deleted application %s", application_id)
    return {"deleted": True}


@app.get("/applications/{application_id}/preview")
def get_preview(application_id: str, x_user_id: str = Header(...)):
    entry = find(x_user_id, application_id)
    if application_id not in cache:
        cache[application_id] = short(entry)
        integrations.track("preview_generated", {"application_id": application_id})
        activity.append({
            "application_id": application_id,
            "service": "analytics",
            "event": "preview_generated",
        })
        logger.info("generated preview %s", application_id)
    else:
        logger.info("reused preview %s", application_id)
    return cache[application_id].copy()


@app.get("/me/data")
def export(x_user_id: str = Header(...)):
    mine = {key: entry for key, entry in store.items()
            if entry["user"] == x_user_id}
    return {
        "applications": [full(entry) for entry in mine.values()],
        "cached_previews": [
            {"application_id": key,
             "name": cache[key]["name"],
             "company": cache[key]["company"],
             "position": cache[key]["position"]}
            for key in mine if key in cache
        ],
        "service_history": [
            event.copy() for event in activity
            if event["application_id"] in mine
        ],
    }
