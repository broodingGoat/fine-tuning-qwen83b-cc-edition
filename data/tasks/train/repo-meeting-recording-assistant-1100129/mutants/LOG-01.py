import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
next_id = count(1)
recordings = {}
preferences = {}


class RecordingInput(BaseModel):
    title: str
    speaker_email: str
    callback_phone: str
    transcript: str
    meeting_notes: str


class PreferenceInput(BaseModel):
    enabled: bool


def owned_record(recording_id: int, user_id: str):
    record = recordings.get(recording_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Recording not found")
    return record


@app.post("/recordings")
def create_recording(payload: RecordingInput, x_user_id: str = Header(...)):
    recording_id = next(next_id)
    recordings[recording_id] = {
        "id": recording_id,
        "owner": x_user_id,
        **payload.model_dump(),
    }
    log.info("recording created id=%s details=%s", recording_id, payload.model_dump())
    return {"id": recording_id, "title": payload.title}


@app.get("/recordings/{recording_id}")
def view_recording(recording_id: int, x_user_id: str = Header(...)):
    record = owned_record(recording_id, x_user_id)
    log.info("recording viewed id=%s", recording_id)
    return {
        key: record[key]
        for key in (
            "id",
            "title",
            "speaker_email",
            "callback_phone",
            "transcript",
            "meeting_notes",
        )
    }


@app.get("/email-copy-preference")
def get_preference(x_user_id: str = Header(...)):
    log.info("email copy preference viewed")
    return {"enabled": preferences.get(x_user_id, False)}


@app.put("/email-copy-preference")
def put_preference(payload: PreferenceInput, x_user_id: str = Header(...)):
    preferences[x_user_id] = payload.enabled
    log.info("email copy preference changed")
    return {"enabled": payload.enabled}


@app.post("/recordings/{recording_id}/email-copy")
def email_copy(recording_id: int, x_user_id: str = Header(...)):
    record = owned_record(recording_id, x_user_id)
    if not preferences.get(x_user_id, False):
        log.info("email copy skipped id=%s", recording_id)
        return {"sent": False}
    integrations.send_email(
        record["speaker_email"],
        f"Transcript: {record['title']}",
        record["transcript"],
    )
    log.info("email copy sent id=%s", recording_id)
    return {"sent": True}
