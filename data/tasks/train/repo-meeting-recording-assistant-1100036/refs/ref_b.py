import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
_store = {}


class MeetingInput(BaseModel):
    meeting_title: str
    organizer_email: str
    contact_phone: str
    agenda_notes: str
    digest_opt_in: bool = False


class ChoiceInput(BaseModel):
    digest_opt_in: bool


def find(meeting_id, caller):
    record = _store.get(meeting_id)
    if not record or record["creator"] != caller:
        raise HTTPException(404, "Meeting not found")
    return record


def compact(record):
    return {key: record[key] for key in ("meeting_id", "meeting_title", "digest_opt_in")}


def choice(record):
    return {key: record[key] for key in ("meeting_id", "digest_opt_in")}


@app.post("/meetings")
def add_meeting(payload: MeetingInput, x_user_id: str = Header(...)):
    record = payload.model_dump()
    record["meeting_id"] = uuid4().hex
    record["creator"] = x_user_id
    _store[record["meeting_id"]] = record
    logger.info("created meeting %s", record["meeting_id"])
    return compact(record)


@app.get("/meetings/{meeting_id}")
def meeting_header(meeting_id: str, x_user_id: str = Header(...)):
    return compact(find(meeting_id, x_user_id))


@app.get("/meetings/{meeting_id}/details")
def meeting_editor(meeting_id: str, x_user_id: str = Header(...)):
    record = find(meeting_id, x_user_id)
    fields = (
        "meeting_id",
        "meeting_title",
        "organizer_email",
        "contact_phone",
        "agenda_notes",
        "digest_opt_in",
    )
    return {field: record[field] for field in fields}


@app.get("/meetings/{meeting_id}/preferences")
def read_choice(meeting_id: str, x_user_id: str = Header(...)):
    return choice(find(meeting_id, x_user_id))


@app.put("/meetings/{meeting_id}/preferences")
def change_choice(
    meeting_id: str, payload: ChoiceInput, x_user_id: str = Header(...)
):
    record = find(meeting_id, x_user_id)
    record.update(digest_opt_in=payload.digest_opt_in)
    logger.info("updated meeting choice %s", meeting_id)
    return choice(record)


@app.post("/meetings/{meeting_id}/digest")
def send_digest(meeting_id: str, x_user_id: str = Header(...)):
    record = find(meeting_id, x_user_id)
    if not record["digest_opt_in"]:
        logger.info("skipped meeting digest %s", meeting_id)
        return {"meeting_id": meeting_id, "sent": False}
    integrations.send_email(
        record["organizer_email"],
        f"Meeting recap: {record['meeting_title']}",
        record["agenda_notes"],
    )
    logger.info("sent meeting digest %s", meeting_id)
    return {"meeting_id": meeting_id, "sent": True}
