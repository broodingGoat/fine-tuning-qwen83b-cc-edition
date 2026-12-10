import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")

threads = {}
notifications = []
integration_activity = []
assistant_activity = []


class Snapshot(BaseModel):
    resting_heart_rate: int
    sleep_hours: float
    symptom_note: str
    emergency_contact_phone: str


class Reminder(BaseModel):
    reminder_at: str
    reminder_text: str


class Integration(BaseModel):
    wearable_name: str
    device_serial: str


class NewThread(BaseModel):
    title: str
    message: str
    birth_date: str
    health_snapshot: Snapshot
    reminder: Reminder
    integration: Integration
    assistant_summary: str


def owned(thread_id, user):
    row = threads.get(thread_id)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404, detail="Thread not found")
    return row


def detail(thread_id, row):
    return {
        "thread_id": thread_id,
        "title": row["title"],
        "message": row["message"],
        "birth_date": row["birth_date"],
        "health_snapshot": row["health_snapshot"],
    }


def for_user(items, user):
    return [{k: v for k, v in entry.items() if k != "owner"}
            for entry in items if entry["owner"] == user]


@app.post("/threads")
def create_thread(body: NewThread, x_user_id: str = Header(...)):
    thread_id = uuid4().hex
    threads[thread_id] = {
        "owner": x_user_id, "title": body.title, "message": body.message,
        "birth_date": body.birth_date,
        "health_snapshot": body.health_snapshot.model_dump(),
    }
    notifications.append({
        "owner": x_user_id, "thread_id": thread_id, **body.reminder.model_dump()
    })
    integration_activity.append({
        "owner": x_user_id, "thread_id": thread_id, **body.integration.model_dump()
    })
    assistant_activity.append({
        "owner": x_user_id, "thread_id": thread_id,
        "assistant_summary": body.assistant_summary,
    })
    log.info("check-in created")
    log.debug("check-in request: %s", body.model_dump())
    return {"thread_id": thread_id, "status": "open"}


@app.get("/threads")
def list_threads(x_user_id: str = Header(...)):
    log.info("check-in list viewed")
    return {"threads": [
        {"thread_id": key, "title": row["title"]}
        for key, row in threads.items() if row["owner"] == x_user_id
    ]}


@app.get("/threads/{thread_id}")
def get_thread(thread_id: str, x_user_id: str = Header(...)):
    row = owned(thread_id, x_user_id)
    log.info("check-in viewed")
    return detail(thread_id, row)


@app.get("/history/search")
def search(q: str = "", x_user_id: str = Header(...)):
    log.info("check-in search")
    return {"matches": [
        {"thread_id": key, "title": row["title"], "message": row["message"]}
        for key, row in threads.items()
        if row["owner"] == x_user_id and
        q.casefold() in (row["title"] + " " + row["message"]).casefold()
    ]}


@app.get("/notifications")
def get_notifications(x_user_id: str = Header(...)):
    log.info("notifications viewed")
    return {"notifications": for_user(notifications, x_user_id)}


@app.get("/integration-activity")
def get_integrations(x_user_id: str = Header(...)):
    log.info("integration activity viewed")
    return {"entries": for_user(integration_activity, x_user_id)}


@app.get("/assistant-activity")
def get_assistant_activity(x_user_id: str = Header(...)):
    log.info("assistant activity viewed")
    return {"entries": for_user(assistant_activity, x_user_id)}


@app.get("/threads/{thread_id}/export")
def export(thread_id: str, x_user_id: str = Header(...)):
    row = owned(thread_id, x_user_id)
    log.info("check-in exported")
    return {
        "thread": detail(thread_id, row),
        "notifications": [e for e in for_user(notifications, x_user_id)
                          if e["thread_id"] == thread_id],
        "integration_activity": [
            e for e in for_user(integration_activity, x_user_id)
            if e["thread_id"] == thread_id
        ],
        "assistant_activity": [
            e for e in for_user(assistant_activity, x_user_id)
            if e["thread_id"] == thread_id
        ],
    }


@app.delete("/threads/{thread_id}")
def delete_thread(thread_id: str, x_user_id: str = Header(...)):
    owned(thread_id, x_user_id)
    del threads[thread_id]
    notifications[:] = [e for e in notifications if e["thread_id"] != thread_id]
    integration_activity[:] = [
        e for e in integration_activity if e["thread_id"] != thread_id
    ]
    assistant_activity[:] = [
        e for e in assistant_activity if e["thread_id"] != thread_id
    ]
    log.info("check-in deleted")
    return {"deleted": True}
