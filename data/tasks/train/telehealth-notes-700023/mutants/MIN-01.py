import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
visits = {}


class VisitInput(BaseModel):
    patient_name: str
    diagnosis: str
    clinician_note: str
    notification_email: str
    reminder_phone: str
    birth_date: str


def caller(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


@app.post("/visits")
def create_visit(data: VisitInput, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    visit_id = str(uuid4())
    visits[visit_id] = {
        **data.model_dump(),
        "owner": owner,
        "status": "queued",
    }
    logger.info("Visit notification queued: %s", visit_id)
    return {
        "visit_id": visit_id,
        "patient_name": data.patient_name,
        "status": "queued",
    }


@app.get("/visits/{visit_id}/notification")
def notification(visit_id: str, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    visit = visits.get(visit_id)
    if visit is None or visit["owner"] != owner:
        raise HTTPException(status_code=404, detail="Not found")
    return {
        "visit_id": visit_id,
        "patient_name": visit["patient_name"],
        "status": visit["status"],
        "diagnosis": visit["diagnosis"],
    }


@app.post("/admin/email-jobs/run")
def run_jobs(body: dict):
    count = 0
    for visit_id, visit in visits.items():
        if visit["status"] != "queued":
            continue
        integrations.send_email(
            visit["notification_email"],
            "Visit note ready",
            "Your telehealth visit note is ready in the app.",
        )
        visit["status"] = "sent"
        count += 1
        logger.info("Visit notification delivered: %s", visit_id)
    return {"sent_count": count}
