import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = itertools.count(1)


class RecordingInput(BaseModel):
    title: str
    transcript: str
    attendee_email: str
    dial_in_phone: str
    meeting_date: str
    meeting_reference: str
    recording_url: str
    duration_seconds: int


class RecordingChanges(BaseModel):
    title: str | None = None
    transcript: str | None = None
    attendee_email: str | None = None
    dial_in_phone: str | None = None
    meeting_date: str | None = None
    meeting_reference: str | None = None
    recording_url: str | None = None
    duration_seconds: int | None = None


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(
        status_code=422,
        content={"detail": jsonable_encoder(exc.errors())},
    )


def owned_record(recording_id, caller):
    entry = records.get(recording_id)
    if entry is None or entry["owner"] != caller:
        raise HTTPException(status_code=404, detail="Recording not found")
    return entry


@app.post("/recordings")
def create(body: RecordingInput, x_user_id: str = Header(...)):
    rid = next(next_id)
    records[rid] = {"owner": x_user_id, "fields": body.model_dump()}
    log.info("recording created id=%s", rid)
    return {"id": rid, "title": body.title}


@app.get("/recordings/{recording_id}")
def view(recording_id: int, x_user_id: str = Header(...)):
    fields = owned_record(recording_id, x_user_id)["fields"]
    log.info("recording viewed id=%s", recording_id)
    return {"id": recording_id, **fields}


@app.patch("/recordings/{recording_id}")
def edit(recording_id: int, body: RecordingChanges, x_user_id: str = Header(...)):
    fields = owned_record(recording_id, x_user_id)["fields"]
    fields.update(body.model_dump(exclude_unset=True))
    log.info("recording updated id=%s", recording_id)
    return {
        "id": recording_id,
        "title": fields["title"],
        "meeting_date": fields["meeting_date"],
        "duration_seconds": fields["duration_seconds"],
    }
