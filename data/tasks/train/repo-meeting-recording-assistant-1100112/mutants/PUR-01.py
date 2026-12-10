import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")

profiles = {}
preferences = {}
recordings = {}
next_id = 1


class ProfileInput(BaseModel):
    contact_email: str
    ready_phone: str


class PreferenceInput(BaseModel):
    enabled: bool


class RecordingInput(BaseModel):
    title: str
    transcript: str
    speaker_notes: str


def identity(user: str | None):
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def owned(recording_id: int, user: str):
    item = recordings.get(recording_id)
    if item is None or item["owner"] != user:
        raise HTTPException(status_code=404, detail="Recording not found")
    return item


@app.put("/profile")
def set_profile(data: ProfileInput, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    profiles[user] = data.model_dump()
    log.info("profile updated")
    return profiles[user].copy()


@app.get("/profile")
def get_profile(x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    if user not in profiles:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profiles[user].copy()


@app.put("/offers/preference")
def set_preference(data: PreferenceInput, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    preferences[user] = data.enabled
    log.info("announcement preference updated")
    return {"enabled": preferences[user]}


@app.get("/offers/preference")
def get_preference(x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    return {"enabled": preferences.get(user, False)}


@app.post("/recordings")
def create_recording(data: RecordingInput, x_user_id: str | None = Header(default=None)):
    global next_id
    user = identity(x_user_id)
    rid = next_id
    next_id += 1
    recordings[rid] = {
        "owner": user,
        "id": rid,
        **data.model_dump(),
        "status": "draft",
    }
    log.info("recording created id=%s", rid)
    return {"id": rid, "title": data.title, "status": "draft"}


@app.get("/recordings/{recording_id}")
def get_recording(recording_id: int, x_user_id: str | None = Header(default=None)):
    item = owned(recording_id, identity(x_user_id))
    return {key: item[key] for key in
            ("id", "title", "transcript", "speaker_notes", "status")}


@app.post("/recordings/{recording_id}/complete")
def complete_recording(recording_id: int, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    item = owned(recording_id, user)
    if user not in profiles:
        raise HTTPException(status_code=400, detail="Profile required")
    if item["status"] == "draft":
        item["status"] = "ready"
        integrations.send_sms(profiles[user]["ready_phone"], "Your recording is ready.")
        segments = sum(bool(line.strip()) for line in item["transcript"].splitlines())
        integrations.track(
            "recording_completed",
            {
                "recording_id": recording_id,
                "segment_count": segments,
                "ready_phone": profiles[user]["ready_phone"],
            },
        )
        log.info("recording completed id=%s", recording_id)
    return {"id": recording_id, "status": "ready"}


@app.post("/admin/offers/dispatch")
def dispatch_offers():
    sent = 0
    for user, details in profiles.items():
        if preferences.get(user, False):
            integrations.send_email(
                details["contact_email"],
                "New meeting recap add-on",
                "Try the new meeting recap add-on.",
            )
            sent += 1
    log.info("announcement dispatch completed count=%s", sent)
    return {"sent": sent}
