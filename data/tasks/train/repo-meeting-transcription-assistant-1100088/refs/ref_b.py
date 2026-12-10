import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")
ids = count(1)
store = {}


class ImportBody(BaseModel):
    meeting_title: str
    meeting_date: str
    audio_filename: str
    organizer_email: str
    callback_phone: str
    speaker_badge_number: str
    prep_notes: str
    transcript_text: str


def find(recording_id):
    entry = store.get(recording_id)
    if entry is None:
        raise HTTPException(404, "Recording not found")
    return entry


def full(entry):
    return {"id": entry["id"], "status": "ready", **entry["fields"]}


@app.post("/recordings")
def add(body: ImportBody, x_user_id: str = Header(...)):
    key = next(ids)
    store[key] = {
        "id": key,
        "owner": x_user_id,
        "fields": body.model_dump(),
    }
    events.info("import completed")
    return {"id": key, "status": "ready"}


@app.get("/recordings")
def mine(x_user_id: str = Header(...)):
    result = []
    for entry in store.values():
        if entry["owner"] == x_user_id:
            fields = entry["fields"]
            result.append({
                "id": entry["id"],
                "meeting_title": fields["meeting_title"],
                "meeting_date": fields["meeting_date"],
            })
    events.info("owner listing opened")
    return {"recordings": result}


@app.get("/recordings/{recording_id}")
def read(recording_id: int, x_user_id: str = Header(...)):
    entry = find(recording_id)
    if entry["owner"] != x_user_id:
        raise HTTPException(404, "Recording not found")
    events.info("recording opened")
    return full(entry)


@app.delete("/recordings/{recording_id}")
def remove(recording_id: int, x_user_id: str = Header(...)):
    entry = find(recording_id)
    if entry["owner"] != x_user_id:
        raise HTTPException(404, "Recording not found")
    store.pop(recording_id)
    events.info("recording removed")
    return {"deleted": True}


@app.get("/admin/recordings")
def review_queue():
    events.info("review queue opened")
    return {"recordings": [full(entry) for entry in store.values()]}


@app.get("/admin/recordings/{recording_id}")
def review(recording_id: int):
    entry = find(recording_id)
    events.info("review item opened")
    return full(entry)
