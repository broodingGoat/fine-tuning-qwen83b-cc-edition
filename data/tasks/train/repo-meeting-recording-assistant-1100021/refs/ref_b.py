import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")

users = {}


class MeetingForm(BaseModel):
    title: str
    start_at: str
    end_at: str
    calendar_email: str
    dial_in_phone: str
    agenda_notes: str


class PreferencesForm(BaseModel):
    notification_email: str | None = None
    weekly_tips: bool | None = None


class MessageForm(BaseModel):
    message: str


def account(user_id):
    if user_id not in users:
        users[user_id] = {
            "preferences": {
                "notification_email": None,
                "weekly_tips": False,
            },
            "meetings": {},
        }
    return users[user_id]


def schedule(meeting):
    return {
        "id": meeting["id"],
        "title": meeting["title"],
        "start_at": meeting["start_at"],
        "end_at": meeting["end_at"],
    }


@app.post("/meetings")
def add_meeting(
    form: MeetingForm, x_user_id: str = Header(...)
):
    record = form.model_dump()
    record["id"] = uuid4().hex
    account(x_user_id)["meetings"][record["id"]] = record
    log.info("created meeting %s", record["id"])
    return schedule(record)


@app.get("/meetings")
def upcoming(x_user_id: str = Header(...)):
    records = account(x_user_id)["meetings"].values()
    log.info("listed meetings")
    return {"meetings": [schedule(record) for record in records]}


@app.get("/meetings/{meeting_id}")
def meeting_detail(meeting_id: str, x_user_id: str = Header(...)):
    record = account(x_user_id)["meetings"].get(meeting_id)
    if record is None:
        raise HTTPException(404, "Meeting not found")
    log.info("opened meeting %s", meeting_id)
    return record.copy()


@app.get("/preferences")
def read_preferences(x_user_id: str = Header(...)):
    log.info("read preferences")
    return account(x_user_id)["preferences"].copy()


@app.put("/preferences")
def change_preferences(
    form: PreferencesForm, x_user_id: str = Header(...)
):
    saved = account(x_user_id)["preferences"]
    for name in form.model_fields_set:
        saved[name] = getattr(form, name)
    log.info("changed preferences")
    return saved.copy()


@app.post("/admin/tips/send")
def deliver_tips(form: MessageForm):
    delivered = 0
    for user in users.values():
        choice = user["preferences"]
        address = choice["notification_email"]
        if choice["weekly_tips"] and address:
            integrations.send_email(
                to=address,
                subject="Weekly meeting planning tips",
                body=form.message,
            )
            delivered += 1
    log.info("delivered weekly tips count=%d", delivered)
    return {"sent": delivered}
