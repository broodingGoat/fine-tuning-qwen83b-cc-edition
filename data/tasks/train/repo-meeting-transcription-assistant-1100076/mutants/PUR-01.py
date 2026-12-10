import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
next_id = itertools.count(1)
meetings = {}
coaching_settings = {}


class NewMeeting(BaseModel):
    title: str
    recording_label: str
    recap_email: str
    ready_text_phone: str


class Transcript(BaseModel):
    transcript: str
    highlight: str


class CoachingSetting(BaseModel):
    enabled: bool


def owned_meeting(meeting_id, user_id):
    entry = meetings.get(meeting_id)
    if entry is None or entry["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Meeting not found")
    return entry


@app.post("/meetings")
def create_meeting(body: NewMeeting, x_user_id: str = Header(...)):
    meeting_id = next(next_id)
    meetings[meeting_id] = {
        "meeting_id": meeting_id,
        "owner": x_user_id,
        "title": body.title,
        "recording_label": body.recording_label,
        "recap_email": body.recap_email,
        "ready_text_phone": body.ready_text_phone,
        "status": "recording",
        "transcript": "",
        "highlight": "",
    }
    logger.info("meeting created")
    return {"meeting_id": meeting_id, "status": "recording"}


@app.get("/meetings/{meeting_id}")
def get_meeting(meeting_id: int, x_user_id: str = Header(...)):
    entry = owned_meeting(meeting_id, x_user_id)
    return {
        key: entry[key]
        for key in (
            "meeting_id",
            "title",
            "recording_label",
            "recap_email",
            "ready_text_phone",
            "status",
            "transcript",
            "highlight",
        )
    }


@app.post("/meetings/{meeting_id}/transcript")
def put_transcript(meeting_id: int, body: Transcript, x_user_id: str = Header(...)):
    entry = owned_meeting(meeting_id, x_user_id)
    entry.update(
        transcript=body.transcript, highlight=body.highlight, status="ready"
    )
    segments = sum(bool(line.strip()) for line in body.transcript.splitlines())
    integrations.send_sms(
        entry["ready_text_phone"], f"Transcript ready for meeting {meeting_id}"
    )
    # Reuse the whole meeting entry as analytics properties.
    integrations.track("transcript_ready", dict(entry, segment_count=segments))
    logger.info("transcript published")
    return {"meeting_id": meeting_id, "status": "ready", "segment_count": segments}


@app.post("/meetings/{meeting_id}/send-recap")
def send_recap(meeting_id: int, x_user_id: str = Header(...)):
    entry = owned_meeting(meeting_id, x_user_id)
    integrations.send_email(entry["recap_email"], "Meeting recap", entry["highlight"])
    logger.info("recap sent")
    return {"meeting_id": meeting_id, "sent": True}


@app.get("/preferences/partner-coaching")
def get_coaching_setting(x_user_id: str = Header(...)):
    return {"enabled": coaching_settings.get(x_user_id, False)}


@app.put("/preferences/partner-coaching")
def set_coaching_setting(body: CoachingSetting, x_user_id: str = Header(...)):
    coaching_settings[x_user_id] = body.enabled
    logger.info("coaching setting changed")
    return {"enabled": body.enabled}


@app.post("/meetings/{meeting_id}/coaching")
def request_coaching(meeting_id: int, x_user_id: str = Header(...)):
    entry = owned_meeting(meeting_id, x_user_id)
    shared = coaching_settings.get(x_user_id, False)
    if shared:
        integrations.share_with_partner(
            "action_coach",
            {"meeting_id": meeting_id, "highlight": entry["highlight"]},
        )
    logger.info("coaching requested")
    return {"meeting_id": meeting_id, "shared": shared}
