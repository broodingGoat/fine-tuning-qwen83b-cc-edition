import logging
from typing import Literal

import integrations
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")

permissions = {}
preferences = {}
recordings = {}
next_recording_id = 1


def caller(x_user_id: str = Header(..., alias="X-User-Id")):
    return x_user_id


class MicrophoneInput(BaseModel):
    status: Literal["prompt", "granted", "denied"]


class PreferenceInput(BaseModel):
    enabled: bool


class NewRecording(BaseModel):
    title: str
    duration_seconds: int
    meeting_notes: str
    recap_email: str


class RecordingUpdate(BaseModel):
    title: str | None = None
    meeting_notes: str | None = None
    recap_email: str | None = None


def owned(recording_id, user_id):
    recording = recordings.get(recording_id)
    # BUG: lookup by ID omits the ownership check used by the listing route.
    if recording is None:
        raise HTTPException(status_code=404, detail="Recording not found")
    return recording


def summary(recording):
    return {
        "recording_id": recording["recording_id"],
        "title": recording["title"],
        "duration_seconds": recording["duration_seconds"],
    }


def detail(recording):
    return {
        **summary(recording),
        "meeting_notes": recording["meeting_notes"],
        "recap_email": recording["recap_email"],
    }


@app.get("/microphone")
def get_microphone(user_id: str = Depends(caller)):
    return {"status": permissions.get(user_id, "prompt")}


@app.put("/microphone")
def put_microphone(payload: MicrophoneInput, user_id: str = Depends(caller)):
    permissions[user_id] = payload.status
    log.info("microphone permission updated")
    return {"status": payload.status}


@app.get("/recap-preference")
def get_preference(user_id: str = Depends(caller)):
    return {"enabled": preferences.get(user_id, False)}


@app.put("/recap-preference")
def put_preference(payload: PreferenceInput, user_id: str = Depends(caller)):
    preferences[user_id] = payload.enabled
    log.info("recap preference updated")
    return {"enabled": payload.enabled}


@app.post("/recordings")
def add_recording(payload: NewRecording, user_id: str = Depends(caller)):
    global next_recording_id
    if permissions.get(user_id, "prompt") != "granted":
        raise HTTPException(status_code=409, detail="Microphone permission required")
    recording_id = next_recording_id
    next_recording_id += 1
    recording = {
        "recording_id": recording_id,
        "owner": user_id,
        **payload.model_dump(),
    }
    recordings[recording_id] = recording
    log.info("recording created id=%s", recording_id)
    return summary(recording)


@app.get("/recordings")
def list_recordings(user_id: str = Depends(caller)):
    return {
        "recordings": [
            summary(recording)
            for recording in recordings.values()
            if recording["owner"] == user_id
        ]
    }


@app.get("/recordings/{recording_id}")
def get_recording(recording_id: int, user_id: str = Depends(caller)):
    return detail(owned(recording_id, user_id))


@app.patch("/recordings/{recording_id}")
def patch_recording(
    recording_id: int, payload: RecordingUpdate, user_id: str = Depends(caller)
):
    recording = owned(recording_id, user_id)
    recording.update(payload.model_dump(exclude_unset=True))
    log.info("recording updated id=%s", recording_id)
    return detail(recording)


@app.post("/recordings/{recording_id}/email-recap")
def email_recap(recording_id: int, user_id: str = Depends(caller)):
    recording = owned(recording_id, user_id)
    if not preferences.get(user_id, False):
        return {"sent": False}
    integrations.send_email(
        recording["recap_email"], recording["title"], recording["meeting_notes"]
    )
    log.info("recording recap sent id=%s", recording_id)
    return {"sent": True}
