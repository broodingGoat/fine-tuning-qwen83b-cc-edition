import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
ids = itertools.count(1)
entries = {}
choices = {}


class Submission(BaseModel):
    title: str
    transcript: str
    public_summary: str
    contributor_handle: str
    coordination_phone: str


class Choice(BaseModel):
    showcase_opt_in: bool


def current_user(x_user_id: str | None):
    if x_user_id is None or not x_user_id.strip():
        raise HTTPException(401, "Contributor required")
    return x_user_id


def find_entry(number: int, user: str):
    entry = entries.get(number)
    if not entry or entry["contributor"] != user:
        raise HTTPException(404, "Trace not found")
    return entry


def display(number, entry):
    return {
        "trace_id": number,
        **entry["submission"],
        "featured": entry["featured"],
    }


@app.post("/traces")
def submit(payload: Submission, x_user_id: str | None = Header(None)):
    user = current_user(x_user_id)
    number = next(ids)
    details = payload.model_dump()
    entries[number] = {
        "contributor": user,
        "submission": details,
        "featured": False,
    }
    integrations.send_sms(
        details["coordination_phone"], f"Trace submission {number} received"
    )
    integrations.track("trace_created", {"trace_id": number})
    log.info("trace_created %s", number)
    return {"trace_id": number, "title": details["title"], "featured": False}


@app.get("/traces/{trace_id}")
def read(trace_id: int, x_user_id: str | None = Header(None)):
    entry = find_entry(trace_id, current_user(x_user_id))
    log.info("trace_viewed %s", trace_id)
    return display(trace_id, entry)


@app.get("/preferences")
def read_choice(x_user_id: str | None = Header(None)):
    user = current_user(x_user_id)
    log.info("preferences_viewed")
    return {"showcase_opt_in": choices.get(user, False)}


@app.put("/preferences")
def change_choice(payload: Choice, x_user_id: str | None = Header(None)):
    user = current_user(x_user_id)
    choices[user] = payload.showcase_opt_in
    log.info("preferences_updated")
    return {"showcase_opt_in": choices[user]}


@app.post("/traces/{trace_id}/feature")
def publish(trace_id: int, x_user_id: str | None = Header(None)):
    user = current_user(x_user_id)
    entry = find_entry(trace_id, user)
    entry["featured"] = True
    selected = choices.get(user, False)
    if selected:
        details = entry["submission"]
        showcase = {
            "trace_id": trace_id,
            "title": details["title"],
            "public_summary": details["public_summary"],
            "contributor_handle": details["contributor_handle"],
        }
        integrations.share_with_partner("trace_showcase", showcase)
    integrations.track("trace_featured", {"trace_id": trace_id})
    log.info("trace_featured %s", trace_id)
    return {"trace_id": trace_id, "featured": True, "showcase_sent": selected}
