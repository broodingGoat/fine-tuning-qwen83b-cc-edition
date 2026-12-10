import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
app.state.meetings = {}
app.state.next_id = 1
logger = logging.getLogger("app")


class MeetingInput(BaseModel):
    meeting_title: str
    attendee_names: list[str]
    meeting_notes: str
    transcript: str


class MeetingChanges(BaseModel):
    meeting_title: str | None = None
    attendee_names: list[str] | None = None
    meeting_notes: str | None = None
    transcript: str | None = None


def owned(meeting_id: int, user_id: str) -> dict:
    row = app.state.meetings.get(meeting_id)
    if row is None or row["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Meeting not found")
    return row


def member_view(row: dict) -> dict:
    return {
        key: row[key]
        for key in (
            "meeting_id",
            "meeting_title",
            "attendee_names",
            "meeting_notes",
            "transcript",
        )
    }


@app.post("/meetings")
def create_meeting(
    incoming: MeetingInput, user_id: str = Header(..., alias="X-User-Id")
):
    meeting_id = app.state.next_id
    app.state.next_id += 1
    row = {
        "meeting_id": meeting_id,
        "owner_id": user_id,
        **incoming.model_dump(),
    }
    app.state.meetings[meeting_id] = row
    logger.info("meeting created")
    return member_view(row)


@app.get("/meetings")
def list_meetings(user_id: str = Header(..., alias="X-User-Id")):
    return [
        {
            "meeting_id": row["meeting_id"],
            "meeting_title": row["meeting_title"],
            "attendee_names": row["attendee_names"],
        }
        for row in app.state.meetings.values()
        if row["owner_id"] == user_id
    ]


@app.get("/meetings/{meeting_id}")
def get_meeting(meeting_id: int, user_id: str = Header(..., alias="X-User-Id")):
    # This lookup checks that the ID exists but overlooks its owner.
    row = app.state.meetings.get(meeting_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Meeting not found")
    logger.info("meeting viewed")
    return member_view(row)


@app.patch("/meetings/{meeting_id}")
def update_meeting(
    meeting_id: int,
    changes: MeetingChanges,
    user_id: str = Header(..., alias="X-User-Id"),
):
    row = owned(meeting_id, user_id)
    row.update(changes.model_dump(exclude_unset=True))
    logger.info("meeting updated")
    return member_view(row)


@app.delete("/meetings/{meeting_id}")
def delete_meeting(meeting_id: int, user_id: str = Header(..., alias="X-User-Id")):
    owned(meeting_id, user_id)
    del app.state.meetings[meeting_id]
    logger.info("meeting deleted")
    return {"deleted": True}


@app.get("/admin/meetings")
def staff_meetings():
    return list(app.state.meetings.values())
