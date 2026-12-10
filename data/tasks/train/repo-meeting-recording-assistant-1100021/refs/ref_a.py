import logging
from itertools import count

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")

_meetings = {}
_preferences = {}
_ids = count(1)


class MeetingInput(BaseModel):
    title: str
    start_at: str
    end_at: str
    calendar_email: str
    dial_in_phone: str
    agenda_notes: str


class PreferenceInput(BaseModel):
    notification_email: str | None = None
    weekly_tips: bool | None = None


class TipInput(BaseModel):
    message: str


def summary(meeting):
    return {
        key: meeting[key]
        for key in ("id", "title", "start_at", "end_at")
    }


def prefs_for(user):
    return _preferences.setdefault(
        user, {"notification_email": None, "weekly_tips": False}
    )


@app.post("/meetings")
def create_meeting(
    body: MeetingInput, x_user_id: str = Header(...)
):
    meeting = {"id": next(_ids), **body.model_dump(), "owner": x_user_id}
    _meetings[meeting["id"]] = meeting
    logger.info("meeting_created id=%s", meeting["id"])
    return summary(meeting)


@app.get("/meetings")
def list_meetings(x_user_id: str = Header(...)):
    logger.info("meetings_listed")
    return {
        "meetings": [
            summary(meeting)
            for meeting in _meetings.values()
            if meeting["owner"] == x_user_id
        ]
    }


@app.get("/meetings/{meeting_id}")
def get_meeting(meeting_id: int, x_user_id: str = Header(...)):
    meeting = _meetings.get(meeting_id)
    if meeting is None or meeting["owner"] != x_user_id:
        raise HTTPException(status_code=404, detail="Meeting not found")
    logger.info("meeting_viewed id=%s", meeting_id)
    return {key: value for key, value in meeting.items() if key != "owner"}


@app.get("/preferences")
def get_preferences(x_user_id: str = Header(...)):
    logger.info("preferences_viewed")
    return prefs_for(x_user_id).copy()


@app.put("/preferences")
def set_preferences(
    body: PreferenceInput, x_user_id: str = Header(...)
):
    preferences = prefs_for(x_user_id)
    updates = body.model_dump(exclude_unset=True)
    preferences.update(updates)
    logger.info("preferences_updated")
    return preferences.copy()


@app.post("/admin/tips/send")
def send_tips(body: TipInput):
    sent = 0
    for preferences in _preferences.values():
        if preferences["weekly_tips"] and preferences["notification_email"]:
            integrations.send_email(
                preferences["notification_email"],
                "Weekly meeting planning tips",
                body.message,
            )
            sent += 1
    logger.info("weekly_tips_sent count=%s", sent)
    return {"sent": sent}
