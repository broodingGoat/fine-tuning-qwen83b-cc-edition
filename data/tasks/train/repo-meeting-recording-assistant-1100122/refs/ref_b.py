import itertools
import logging
from dataclasses import dataclass

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
ids = itertools.count(1)
microphones: dict[str, str] = {}
recap_choices: dict[str, bool] = {}


@dataclass
class Recording:
    recording_id: int
    owner: str
    title: str
    duration_seconds: int
    meeting_notes: str
    recap_email: str

    def card(self):
        return {
            "recording_id": self.recording_id,
            "title": self.title,
            "duration_seconds": self.duration_seconds,
        }

    def full(self):
        return {
            **self.card(),
            "meeting_notes": self.meeting_notes,
            "recap_email": self.recap_email,
        }


saved: dict[int, Recording] = {}


def find(recording_id: int, owner: str) -> Recording:
    item = saved.get(recording_id)
    if item is None or item.owner != owner:
        raise HTTPException(404, "Recording not found")
    return item


class PermissionBody(BaseModel):
    status: str


class ChoiceBody(BaseModel):
    enabled: bool


class CreateBody(BaseModel):
    title: str
    duration_seconds: int
    meeting_notes: str
    recap_email: str


class EditBody(BaseModel):
    title: str | None = None
    meeting_notes: str | None = None
    recap_email: str | None = None


@app.get("/microphone")
def microphone(x_user_id: str = Header(...)):
    return {"status": microphones.get(x_user_id, "prompt")}


@app.put("/microphone")
def set_microphone(body: PermissionBody, x_user_id: str = Header(...)):
    if body.status not in ("prompt", "granted", "denied"):
        raise HTTPException(422, "Invalid microphone status")
    microphones[x_user_id] = body.status
    logger.info("microphone permission changed")
    return {"status": body.status}


@app.get("/recap-preference")
def preference(x_user_id: str = Header(...)):
    return {"enabled": recap_choices.get(x_user_id, False)}


@app.put("/recap-preference")
def set_preference(body: ChoiceBody, x_user_id: str = Header(...)):
    recap_choices[x_user_id] = body.enabled
    logger.info("recap preference changed")
    return {"enabled": body.enabled}


@app.post("/recordings")
def create(body: CreateBody, x_user_id: str = Header(...)):
    if microphones.get(x_user_id, "prompt") != "granted":
        raise HTTPException(409, "Microphone permission required")
    item = Recording(next(ids), x_user_id, **body.model_dump())
    saved[item.recording_id] = item
    logger.info("recording created id=%s", item.recording_id)
    return item.card()


@app.get("/recordings")
def recordings(x_user_id: str = Header(...)):
    return {"recordings": [item.card() for item in saved.values() if item.owner == x_user_id]}


@app.get("/recordings/{recording_id}")
def recording(recording_id: int, x_user_id: str = Header(...)):
    return find(recording_id, x_user_id).full()


@app.patch("/recordings/{recording_id}")
def edit(recording_id: int, body: EditBody, x_user_id: str = Header(...)):
    item = find(recording_id, x_user_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(item, field, value)
    logger.info("recording updated id=%s", recording_id)
    return item.full()


@app.post("/recordings/{recording_id}/email-recap")
def email_recap(recording_id: int, x_user_id: str = Header(...)):
    item = find(recording_id, x_user_id)
    if recap_choices.get(x_user_id, False) is False:
        return {"sent": False}
    integrations.send_email(item.recap_email, item.title, item.meeting_notes)
    logger.info("recording recap sent id=%s", recording_id)
    return {"sent": True}
