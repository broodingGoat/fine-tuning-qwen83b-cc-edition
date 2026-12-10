import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


log = logging.getLogger("app")
app = FastAPI()


class MeetingInput(BaseModel):
    title: str
    recording_label: str
    recap_email: str
    ready_text_phone: str


class TranscriptInput(BaseModel):
    transcript: str
    highlight: str


class PreferenceInput(BaseModel):
    enabled: bool


@dataclass
class Meeting:
    owner: str
    title: str
    recording_label: str
    recap_email: str
    ready_text_phone: str
    status: str = "recording"
    transcript: str = ""
    highlight: str = ""


class Memory:
    def __init__(self):
        self.rows = {}
        self.settings = {}
        self.sequence = 0

    def add(self, owner, payload):
        self.sequence += 1
        self.rows[self.sequence] = Meeting(owner=owner, **payload.model_dump())
        return self.sequence

    def find(self, number, owner):
        row = self.rows.get(number)
        if row is None or row.owner != owner:
            raise HTTPException(404, "Meeting not found")
        return row

    def coaching_enabled(self, owner):
        return self.settings.get(owner, False)


store = Memory()


@app.post("/meetings")
def add_meeting(body: MeetingInput, x_user_id: str = Header(...)):
    number = store.add(x_user_id, body)
    log.info("meeting created")
    return dict(meeting_id=number, status="recording")


@app.get("/meetings/{meeting_id}")
def read_meeting(meeting_id: int, x_user_id: str = Header(...)):
    row = store.find(meeting_id, x_user_id)
    return dict(
        meeting_id=meeting_id,
        title=row.title,
        recording_label=row.recording_label,
        recap_email=row.recap_email,
        ready_text_phone=row.ready_text_phone,
        status=row.status,
        transcript=row.transcript,
        highlight=row.highlight,
    )


@app.post("/meetings/{meeting_id}/transcript")
def publish(meeting_id: int, body: TranscriptInput, x_user_id: str = Header(...)):
    row = store.find(meeting_id, x_user_id)
    row.transcript = body.transcript
    row.highlight = body.highlight
    row.status = "ready"
    count = len([line for line in body.transcript.splitlines() if line.strip()])
    integrations.send_sms(
        phone=row.ready_text_phone,
        text=f"Transcript ready for meeting {meeting_id}",
    )
    integrations.track(
        event="transcript_ready",
        properties=dict(meeting_id=meeting_id, segment_count=count),
    )
    log.info("transcript published")
    return dict(meeting_id=meeting_id, status=row.status, segment_count=count)


@app.post("/meetings/{meeting_id}/send-recap")
def email_recap(meeting_id: int, x_user_id: str = Header(...)):
    row = store.find(meeting_id, x_user_id)
    integrations.send_email(
        to=row.recap_email, subject="Meeting recap", body=row.highlight
    )
    log.info("recap sent")
    return dict(meeting_id=meeting_id, sent=True)


@app.get("/preferences/partner-coaching")
def read_preference(x_user_id: str = Header(...)):
    return dict(enabled=store.coaching_enabled(x_user_id))


@app.put("/preferences/partner-coaching")
def write_preference(body: PreferenceInput, x_user_id: str = Header(...)):
    store.settings[x_user_id] = body.enabled
    log.info("coaching setting changed")
    return dict(enabled=store.coaching_enabled(x_user_id))


@app.post("/meetings/{meeting_id}/coaching")
def share_highlight(meeting_id: int, x_user_id: str = Header(...)):
    row = store.find(meeting_id, x_user_id)
    enabled = store.coaching_enabled(x_user_id)
    if enabled:
        integrations.share_with_partner(
            partner="action_coach",
            data=dict(meeting_id=meeting_id, highlight=row.highlight),
        )
    log.info("coaching requested")
    return dict(meeting_id=meeting_id, shared=enabled)
