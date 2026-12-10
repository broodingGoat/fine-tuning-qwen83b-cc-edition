import logging
import uuid
from dataclasses import dataclass

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")


class NewVisit(BaseModel):
    patient_name: str
    diagnosis: str
    clinician_note: str
    notification_email: str
    reminder_phone: str
    birth_date: str


@dataclass
class Entry:
    owner: str
    details: NewVisit
    status: str = "queued"


class VisitStore:
    def __init__(self):
        self.entries: dict[str, Entry] = {}

    def add(self, owner: str, details: NewVisit):
        key = uuid.uuid4().hex
        self.entries[key] = Entry(owner=owner, details=details)
        return key

    def owned(self, key: str, owner: str):
        entry = self.entries.get(key)
        if entry is None or entry.owner != owner:
            raise HTTPException(404, "Not found")
        return entry

    def deliver(self):
        sent = 0
        for key, entry in self.entries.items():
            if entry.status == "queued":
                integrations.send_email(
                    to=entry.details.notification_email,
                    subject="Visit note ready",
                    body="Your telehealth visit note is ready in the app.",
                )
                entry.status = "sent"
                sent += 1
                log.info("Delivered note-ready email for visit %s", key)
        return sent


store = VisitStore()


def require_user(value):
    if value is None or not value.strip():
        raise HTTPException(401, "Authentication required")
    return value


@app.post("/visits")
def add_visit(data: NewVisit, x_user_id: str | None = Header(None)):
    key = store.add(require_user(x_user_id), data)
    log.info("Queued note-ready email for visit %s", key)
    return {"visit_id": key, "patient_name": data.patient_name, "status": "queued"}


@app.get("/visits/{visit_id}/notification")
def get_notification(visit_id: str, x_user_id: str | None = Header(None)):
    entry = store.owned(visit_id, require_user(x_user_id))
    return {
        "visit_id": visit_id,
        "patient_name": entry.details.patient_name,
        "status": entry.status,
    }


@app.post("/admin/email-jobs/run")
def deliver_jobs(body: dict):
    return {"sent_count": store.deliver()}
