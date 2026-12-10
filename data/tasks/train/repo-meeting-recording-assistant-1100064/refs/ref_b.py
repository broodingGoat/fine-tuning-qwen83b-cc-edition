import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
rows = []
next_meeting_id = 1


class MeetingInput(BaseModel):
    title: str
    started_at: str
    transcript: str
    summary: str
    organizer_email: str
    dial_in_phone: str


class EditInput(BaseModel):
    title: str | None = None
    summary: str | None = None


def find_for_user(meeting_id: int, user: str):
    for row in rows:
        if row["id"] == meeting_id and row["user"] == user:
            return row
    raise HTTPException(404, "Meeting not found")


def select(row, fields):
    return {field: row[field] for field in fields}


CARD_FIELDS = ("id", "title", "started_at")
DETAIL_FIELDS = CARD_FIELDS + (
    "transcript", "summary", "organizer_email", "dial_in_phone"
)
UPDATE_FIELDS = CARD_FIELDS + ("summary",)


@app.post("/meetings")
def add(data: MeetingInput, x_user_id: str = Header(...)):
    global next_meeting_id
    row = data.model_dump()
    row["user"] = x_user_id
    row["id"] = next_meeting_id
    next_meeting_id += 1
    rows.append(row)
    log.info("created meeting %s", row["id"])
    return select(row, CARD_FIELDS)


@app.get("/meetings")
def index(x_user_id: str = Header(...)):
    result = [select(row, CARD_FIELDS) for row in rows if row["user"] == x_user_id]
    log.info("listed meetings")
    return result


@app.get("/meetings/{meeting_id}")
def show(meeting_id: int, x_user_id: str = Header(...)):
    row = find_for_user(meeting_id, x_user_id)
    log.info("viewed meeting %s", meeting_id)
    return select(row, DETAIL_FIELDS)


@app.patch("/meetings/{meeting_id}")
def edit(meeting_id: int, data: EditInput, x_user_id: str = Header(...)):
    row = find_for_user(meeting_id, x_user_id)
    changes = data.model_dump(exclude_unset=True)
    for field in ("title", "summary"):
        if field in changes:
            row[field] = changes[field]
    log.info("updated meeting %s", meeting_id)
    return select(row, UPDATE_FIELDS)
