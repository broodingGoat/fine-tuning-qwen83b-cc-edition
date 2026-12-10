import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
meetings = {}
ids = count(1)


class NewMeeting(BaseModel):
    title: str
    started_at: str
    transcript: str
    summary: str
    organizer_email: str
    dial_in_phone: str


class MeetingChanges(BaseModel):
    title: str | None = None
    summary: str | None = None


def card(meeting):
    return {field: meeting[field] for field in ("id", "title", "started_at")}


def owned(meeting_id, user_id):
    meeting = meetings.get(meeting_id)
    if meeting is None or meeting["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Meeting not found")
    return meeting


@app.post("/meetings")
def create_meeting(body: NewMeeting, x_user_id: str = Header(...)):
    meeting_id = next(ids)
    meeting = {"id": meeting_id, "owner": x_user_id, **body.model_dump()}
    meetings[meeting_id] = meeting
    logger.info("meeting_created id=%s", meeting_id)
    return card(meeting)


@app.get("/meetings")
def list_meetings(x_user_id: str = Header(...)):
    logger.info("meetings_listed")
    return [card(m) for m in meetings.values() if m["owner"] == x_user_id]


@app.get("/meetings/{meeting_id}")
def get_meeting(meeting_id: int, x_user_id: str = Header(...)):
    meeting = owned(meeting_id, x_user_id)
    logger.info("meeting_viewed id=%s", meeting_id)
    return {key: value for key, value in meeting.items() if key != "owner"}


@app.patch("/meetings/{meeting_id}")
def update_meeting(meeting_id: int, body: MeetingChanges, x_user_id: str = Header(...)):
    meeting = meetings.get(meeting_id)
    if meeting is None:
        raise HTTPException(status_code=404, detail="Meeting not found")
    meeting.update(body.model_dump(exclude_unset=True))
    logger.info("meeting_updated id=%s", meeting_id)
    return {field: meeting[field] for field in ("id", "title", "started_at", "summary")}
