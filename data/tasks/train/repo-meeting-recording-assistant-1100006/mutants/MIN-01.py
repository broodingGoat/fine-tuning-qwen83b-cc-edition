import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")

contacts = {}
preferences = {}
meetings = {}
next_meeting_id = 1


class ContactInput(BaseModel):
    display_name: str
    contact_email: str
    contact_phone: str


class MeetingInput(BaseModel):
    title: str
    participant_email: str
    dial_in_phone: str
    producer_notes: str


class StatusInput(BaseModel):
    recording_status: str
    transcription_status: str


class PreferenceInput(BaseModel):
    product_updates: bool


class UpdateInput(BaseModel):
    subject: str
    body: str


def summary(meeting):
    return {
        key: meeting[key]
        for key in ("id", "title", "recording_status", "transcription_status")
    }


def owned(meeting_id, user):
    meeting = meetings.get(meeting_id)
    if meeting is None or meeting["owner"] != user:
        raise HTTPException(status_code=404, detail="Meeting not found")
    return meeting


@app.post("/contact")
def save_contact(data: ContactInput, user: str = Header(..., alias="X-User-Id")):
    contacts[user] = data.model_dump()
    log.info("contact saved")
    return {"saved": True}


@app.get("/contact")
def get_contact(user: str = Header(..., alias="X-User-Id")):
    value = contacts.get(user)
    if value is None:
        raise HTTPException(status_code=404, detail="Contact not found")
    return {"display_name": value["display_name"]}


@app.post("/meetings")
def add_meeting(data: MeetingInput, user: str = Header(..., alias="X-User-Id")):
    global next_meeting_id
    meeting_id = next_meeting_id
    next_meeting_id += 1
    meeting = {
        **data.model_dump(),
        "id": meeting_id,
        "owner": user,
        "recording_status": "not_started",
        "transcription_status": "pending",
    }
    meetings[meeting_id] = meeting
    log.info("meeting created id=%s", meeting_id)
    return summary(meeting)


@app.get("/meetings")
def list_meetings(user: str = Header(..., alias="X-User-Id")):
    return {"meetings": [summary(m) for m in meetings.values() if m["owner"] == user]}


@app.get("/meetings/{meeting_id}")
def get_meeting(meeting_id: int, user: str = Header(..., alias="X-User-Id")):
    meeting = owned(meeting_id, user)
    # The detail handler serializes its storage row rather than its display summary.
    return {
        **summary(meeting),
        "participant_email": meeting["participant_email"],
        "dial_in_phone": meeting["dial_in_phone"],
        "producer_notes": meeting["producer_notes"],
    }


@app.post("/meetings/{meeting_id}/status")
def set_status(
    meeting_id: int, data: StatusInput, user: str = Header(..., alias="X-User-Id")
):
    meeting = owned(meeting_id, user)
    meeting["recording_status"] = data.recording_status
    meeting["transcription_status"] = data.transcription_status
    log.info("meeting status changed id=%s", meeting_id)
    return summary(meeting)


@app.get("/preferences")
def get_preferences(user: str = Header(..., alias="X-User-Id")):
    return {"product_updates": preferences.get(user, False)}


@app.put("/preferences")
def put_preferences(data: PreferenceInput, user: str = Header(..., alias="X-User-Id")):
    preferences[user] = data.product_updates
    log.info("product update preference changed")
    return {"product_updates": preferences[user]}


@app.post("/admin/product-update")
def product_update(data: UpdateInput):
    sent = 0
    for user, contact in contacts.items():
        if preferences.get(user, False):
            integrations.send_email(contact["contact_email"], data.subject, data.body)
            sent += 1
    log.info("product update dispatched count=%s", sent)
    return {"sent": sent}
