import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class Contact(BaseModel):
    contact_email: str
    ready_phone: str


class Choice(BaseModel):
    enabled: bool


class Capture(BaseModel):
    title: str
    transcript: str
    speaker_notes: str


@dataclass
class Recording:
    owner: str
    title: str
    transcript: str
    speaker_notes: str
    status: str = "draft"


contacts: dict[str, Contact] = {}
choices: dict[str, bool] = {}
captures: dict[int, Recording] = {}


def caller(header):
    if header is None or not header.strip():
        raise HTTPException(401, "Authentication required")
    return header


def find(rid, header):
    user = caller(header)
    capture = captures.get(rid)
    if capture is None or capture.owner != user:
        raise HTTPException(404, "Recording not found")
    return capture


@app.put("/profile")
def update_contact(payload: Contact, x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    contacts[user] = payload
    logger.info("contact saved")
    return payload.model_dump()


@app.get("/profile")
def read_contact(x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    contact = contacts.get(user)
    if contact is None:
        raise HTTPException(404, "Profile not found")
    return contact.model_dump()


@app.put("/offers/preference")
def update_choice(payload: Choice, x_user_id: str | None = Header(None)):
    choices[caller(x_user_id)] = payload.enabled
    logger.info("offer choice saved")
    return {"enabled": payload.enabled}


@app.get("/offers/preference")
def read_choice(x_user_id: str | None = Header(None)):
    return {"enabled": choices.get(caller(x_user_id), False)}


@app.post("/recordings")
def add_capture(payload: Capture, x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    rid = len(captures) + 1
    captures[rid] = Recording(owner=user, **payload.model_dump())
    logger.info("capture added id=%d", rid)
    return {"id": rid, "title": payload.title, "status": "draft"}


@app.get("/recordings/{recording_id}")
def read_capture(recording_id: int, x_user_id: str | None = Header(None)):
    item = find(recording_id, x_user_id)
    return {
        "id": recording_id,
        "title": item.title,
        "transcript": item.transcript,
        "speaker_notes": item.speaker_notes,
        "status": item.status,
    }


@app.post("/recordings/{recording_id}/complete")
def finish_capture(recording_id: int, x_user_id: str | None = Header(None)):
    item = find(recording_id, x_user_id)
    contact = contacts.get(item.owner)
    if contact is None:
        raise HTTPException(400, "Profile required")
    if item.status != "ready":
        item.status = "ready"
        integrations.send_sms(phone=contact.ready_phone, text="Your recording is ready.")
        integrations.track(
            event="recording_completed",
            properties={
                "recording_id": recording_id,
                "segment_count": len([s for s in item.transcript.splitlines() if s.strip()]),
            },
        )
        logger.info("capture ready id=%d", recording_id)
    return {"id": recording_id, "status": item.status}


@app.post("/admin/offers/dispatch")
def send_announcements():
    recipients = [
        contact.contact_email
        for user, contact in contacts.items()
        if choices.get(user, False)
    ]
    for address in recipients:
        integrations.send_email(
            to=address,
            subject="New meeting recap add-on",
            body="Try the new meeting recap add-on.",
        )
    logger.info("offer dispatch count=%d", len(recipients))
    return {"sent": len(recipients)}
