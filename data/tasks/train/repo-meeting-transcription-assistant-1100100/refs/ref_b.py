import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


log = logging.getLogger("app")
app = FastAPI()
app.state.meetings = {}
app.state.next_id = 1


class NewMeeting(BaseModel):
    meeting_title: str
    attendee_names: list[str]
    meeting_notes: str
    transcript: str


class EditMeeting(BaseModel):
    meeting_title: str | None = None
    attendee_names: list[str] | None = None
    meeting_notes: str | None = None
    transcript: str | None = None


@dataclass
class Meeting:
    number: int
    owner: str
    title: str
    people: list[str]
    notes: str
    words: str

    def member_response(self):
        return {
            "meeting_id": self.number,
            "meeting_title": self.title,
            "attendee_names": self.people,
            "meeting_notes": self.notes,
            "transcript": self.words,
        }

    def staff_response(self):
        return {"owner_id": self.owner, **self.member_response()}


def find_for_member(number: int, member: str) -> Meeting:
    meeting = app.state.meetings.get(number)
    if meeting is None or meeting.owner != member:
        raise HTTPException(404, "Meeting not found")
    return meeting


@app.post("/meetings")
def add(body: NewMeeting, member: str = Header(..., alias="X-User-Id")):
    number = app.state.next_id
    app.state.next_id = number + 1
    meeting = Meeting(
        number,
        member,
        body.meeting_title,
        list(body.attendee_names),
        body.meeting_notes,
        body.transcript,
    )
    app.state.meetings[number] = meeting
    log.info("meeting created")
    return meeting.member_response()


@app.get("/meetings")
def mine(member: str = Header(..., alias="X-User-Id")):
    result = []
    for meeting in app.state.meetings.values():
        if meeting.owner == member:
            result.append(
                {
                    "meeting_id": meeting.number,
                    "meeting_title": meeting.title,
                    "attendee_names": meeting.people,
                }
            )
    return result


@app.get("/meetings/{meeting_id}")
def read(meeting_id: int, member: str = Header(..., alias="X-User-Id")):
    meeting = find_for_member(meeting_id, member)
    log.info("meeting viewed")
    return meeting.member_response()


@app.patch("/meetings/{meeting_id}")
def edit(
    meeting_id: int,
    body: EditMeeting,
    member: str = Header(..., alias="X-User-Id"),
):
    meeting = find_for_member(meeting_id, member)
    changes = body.model_dump(exclude_unset=True)
    mapping = {
        "meeting_title": "title",
        "attendee_names": "people",
        "meeting_notes": "notes",
        "transcript": "words",
    }
    for field, value in changes.items():
        setattr(meeting, mapping[field], value)
    log.info("meeting updated")
    return meeting.member_response()


@app.delete("/meetings/{meeting_id}")
def remove(meeting_id: int, member: str = Header(..., alias="X-User-Id")):
    find_for_member(meeting_id, member)
    app.state.meetings.pop(meeting_id)
    log.info("meeting deleted")
    return {"deleted": True}


@app.get("/admin/meetings")
def staff_listing():
    return [meeting.staff_response() for meeting in app.state.meetings.values()]
