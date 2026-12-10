import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
meetings = {}


class NewMeeting(BaseModel):
    meeting_title: str
    organizer_email: str
    contact_phone: str
    agenda_notes: str
    digest_opt_in: bool = False


class Preference(BaseModel):
    digest_opt_in: bool


def meeting_for(meeting_id: str, user_id: str):
    meeting = meetings.get(meeting_id)
    if meeting is None or meeting["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Meeting not found")
    return meeting


def header(meeting_id: str, meeting: dict):
    return {
        "meeting_id": meeting_id,
        "meeting_title": meeting["meeting_title"],
        "digest_opt_in": meeting["digest_opt_in"],
    }


@app.post("/meetings")
def create_meeting(data: NewMeeting, x_user_id: str = Header(...)):
    meeting_id = uuid4().hex
    meetings[meeting_id] = {"owner": x_user_id, **data.model_dump()}
    log.info("meeting_created id=%s", meeting_id)
    return header(meeting_id, meetings[meeting_id])


@app.get("/meetings/{meeting_id}")
def get_meeting(meeting_id: str, x_user_id: str = Header(...)):
    return header(meeting_id, meeting_for(meeting_id, x_user_id))


@app.get("/meetings/{meeting_id}/details")
def get_details(meeting_id: str, x_user_id: str = Header(...)):
    meeting = meeting_for(meeting_id, x_user_id)
    return {
        **header(meeting_id, meeting),
        "organizer_email": meeting["organizer_email"],
        "contact_phone": meeting["contact_phone"],
        "agenda_notes": meeting["agenda_notes"],
    }


@app.get("/meetings/{meeting_id}/preferences")
def get_preferences(meeting_id: str, x_user_id: str = Header(...)):
    meeting = meeting_for(meeting_id, x_user_id)
    return {"meeting_id": meeting_id, "digest_opt_in": meeting["digest_opt_in"]}


@app.put("/meetings/{meeting_id}/preferences")
def set_preferences(
    meeting_id: str, data: Preference, x_user_id: str = Header(...)
):
    meeting = meeting_for(meeting_id, x_user_id)
    meeting["digest_opt_in"] = data.digest_opt_in
    log.info("meeting_preference_updated id=%s", meeting_id)
    return {"meeting_id": meeting_id, "digest_opt_in": meeting["digest_opt_in"]}


@app.post("/meetings/{meeting_id}/digest")
def dispatch_digest(meeting_id: str, x_user_id: str = Header(...)):
    meeting = meeting_for(meeting_id, x_user_id)
    sent = False
    if meeting["digest_opt_in"]:
        integrations.send_email(
            to=meeting["organizer_email"],
            subject=f"Meeting recap: {meeting['meeting_title']}",
            body=meeting["agenda_notes"],
        )
        sent = True
    log.info("meeting_digest_checked id=%s sent=%s", meeting_id, sent)
    return {"meeting_id": meeting_id, "sent": sent}
