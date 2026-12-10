import logging

from fastapi import APIRouter, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
routes = APIRouter()
events = logging.getLogger("app")

store: dict[int, tuple[str, dict]] = {}
sequence = 0


class Meeting(BaseModel):
    title: str
    transcript: str
    attendee_email: str
    dial_in_phone: str
    meeting_date: str
    meeting_reference: str
    recording_url: str
    duration_seconds: int


class EditMeeting(BaseModel):
    title: str | None = None
    transcript: str | None = None
    attendee_email: str | None = None
    dial_in_phone: str | None = None
    meeting_date: str | None = None
    meeting_reference: str | None = None
    recording_url: str | None = None
    duration_seconds: int | None = None


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def find(recording_id: int, user_id: str) -> dict:
    saved = store.get(recording_id)
    if not saved or saved[0] != user_id:
        raise HTTPException(404, "Recording not found")
    return saved[1]


@routes.post("/recordings")
async def add_recording(meeting: Meeting, x_user_id: str = Header(...)):
    global sequence
    sequence += 1
    store[sequence] = (x_user_id, meeting.model_dump())
    events.info("created recording %d", sequence)
    return dict(id=sequence, title=meeting.title)


@routes.get("/recordings/{recording_id}")
async def read_recording(recording_id: int, x_user_id: str = Header(...)):
    result = dict(find(recording_id, x_user_id))
    events.info("viewed recording %d", recording_id)
    result["id"] = recording_id
    return result


@routes.patch("/recordings/{recording_id}")
async def revise_recording(
    recording_id: int, changes: EditMeeting, x_user_id: str = Header(...)
):
    result = find(recording_id, x_user_id)
    for key, value in changes.model_dump(exclude_unset=True).items():
        result[key] = value
    events.info("updated recording %d", recording_id)
    return {
        "id": recording_id,
        "title": result["title"],
        "meeting_date": result["meeting_date"],
        "duration_seconds": result["duration_seconds"],
    }


app.include_router(routes)
