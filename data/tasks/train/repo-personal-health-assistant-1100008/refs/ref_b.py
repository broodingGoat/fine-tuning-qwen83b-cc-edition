import logging
import uuid

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
checkins = {}


class HealthSnapshot(BaseModel):
    resting_heart_rate: int
    sleep_hours: float
    symptom_note: str
    emergency_contact_phone: str


class ReminderInput(BaseModel):
    reminder_at: str
    reminder_text: str


class WearableInput(BaseModel):
    wearable_name: str
    device_serial: str


class CheckInInput(BaseModel):
    title: str
    message: str
    birth_date: str
    health_snapshot: HealthSnapshot
    reminder: ReminderInput
    integration: WearableInput
    assistant_summary: str


def visible(user):
    return ((key, entry) for key, entry in checkins.items()
            if entry["user"] == user)


def find(key, user):
    entry = checkins.get(key)
    if not entry or entry["user"] != user:
        raise HTTPException(404, "Thread not found")
    return entry


def thread_view(key, entry):
    data = entry["content"]
    return {"thread_id": key, **data}


def activity(entry, key, kind):
    return {"thread_id": key, **entry[kind]}


@app.post("/threads")
def add(payload: CheckInInput, x_user_id: str = Header(...)):
    key = str(uuid.uuid4())
    checkins[key] = {
        "user": x_user_id,
        "content": {
            "title": payload.title,
            "message": payload.message,
            "birth_date": payload.birth_date,
            "health_snapshot": payload.health_snapshot.model_dump(),
        },
        "notification": payload.reminder.model_dump(),
        "integration": payload.integration.model_dump(),
        "assistant": {"assistant_summary": payload.assistant_summary},
    }
    logger.info("created check-in")
    return {"thread_id": key, "status": "open"}


@app.get("/threads")
def index(x_user_id: str = Header(...)):
    logger.info("listed check-ins")
    return {"threads": [
        {"thread_id": key, "title": item["content"]["title"]}
        for key, item in visible(x_user_id)
    ]}


@app.get("/threads/{thread_id}")
def read(thread_id: str, x_user_id: str = Header(...)):
    item = find(thread_id, x_user_id)
    logger.info("read check-in")
    return thread_view(thread_id, item)


@app.get("/history/search")
def history(q: str = "", x_user_id: str = Header(...)):
    matches = []
    for key, item in visible(x_user_id):
        content = item["content"]
        if q.casefold() in (content["title"] + " " + content["message"]).casefold():
            matches.append({
                "thread_id": key, "title": content["title"],
                "message": content["message"],
            })
    logger.info("searched check-ins")
    return {"matches": matches}


@app.get("/notifications")
def reminders(x_user_id: str = Header(...)):
    logger.info("listed notifications")
    return {"notifications": [
        activity(item, key, "notification") for key, item in visible(x_user_id)
    ]}


@app.get("/integration-activity")
def wearable_events(x_user_id: str = Header(...)):
    logger.info("listed integration activity")
    return {"entries": [
        activity(item, key, "integration") for key, item in visible(x_user_id)
    ]}


@app.get("/assistant-activity")
def assistant_events(x_user_id: str = Header(...)):
    logger.info("listed assistant activity")
    return {"entries": [
        activity(item, key, "assistant") for key, item in visible(x_user_id)
    ]}


@app.get("/threads/{thread_id}/export")
def export_thread(thread_id: str, x_user_id: str = Header(...)):
    item = find(thread_id, x_user_id)
    logger.info("exported check-in")
    return {
        "thread": thread_view(thread_id, item),
        "notifications": [activity(item, thread_id, "notification")],
        "integration_activity": [activity(item, thread_id, "integration")],
        "assistant_activity": [activity(item, thread_id, "assistant")],
    }


@app.delete("/threads/{thread_id}")
def remove(thread_id: str, x_user_id: str = Header(...)):
    find(thread_id, x_user_id)
    checkins.pop(thread_id)
    logger.info("deleted check-in")
    return {"deleted": True}
