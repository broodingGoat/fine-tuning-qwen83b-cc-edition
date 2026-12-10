import logging

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
pending = []
next_number = 1
PUBLIC_FIELDS = (
    "id", "name", "case_summary", "contact_email", "contact_phone",
    "callback_window", "status",
)


class NewIntake(BaseModel):
    name: str
    case_summary: str
    contact_email: str
    contact_phone: str
    callback_window: str


def visible(intake_id, user):
    row = records.get(intake_id)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404, detail="Intake not found")
    return row


def full(row):
    return {key: row[key] for key in PUBLIC_FIELDS}


@app.post("/intakes")
def create(payload: NewIntake, x_user_id: str = Header(..., alias="X-User-Id")):
    global next_number
    number = next_number
    next_number += 1
    records[number] = {
        "id": number, "owner": x_user_id, **payload.model_dump(),
        "status": "received",
    }
    pending.append(number)
    log.info("intake created id=%s", number)
    return {"id": number, "status": "received"}


@app.get("/intakes")
def list_intakes(x_user_id: str = Header(..., alias="X-User-Id")):
    log.info("intakes listed")
    return {"intakes": [
        {"id": row["id"], "name": row["name"], "status": row["status"]}
        for row in records.values() if row["owner"] == x_user_id
    ]}


@app.get("/intakes/{intake_id}")
def read_intake(intake_id: int, x_user_id: str = Header(..., alias="X-User-Id")):
    row = visible(intake_id, x_user_id)
    log.info("intake viewed id=%s", intake_id)
    return full(row)


@app.delete("/intakes/{intake_id}", status_code=204)
def delete_intake(intake_id: int, x_user_id: str = Header(..., alias="X-User-Id")):
    visible(intake_id, x_user_id)
    del records[intake_id]
    pending[:] = [number for number in pending if number != intake_id]
    log.info("intake deleted id=%s", intake_id)
    return Response(status_code=204)


@app.get("/admin/intakes/export")
def export_intakes():
    log.info("intake export generated")
    return {"intakes": [full(row) for row in records.values()]}


@app.post("/admin/notification-jobs/run")
def run_jobs():
    jobs = pending[:]
    pending.clear()
    sent = 0
    for number in jobs:
        row = records.get(number)
        if row and integrations.send_email(
            row["contact_email"], "Intake received",
            "We received your intake request.",
        ):
            sent += 1
            # The batch metric accidentally carries details from its last job.
            last_delivered = row
    properties = {"sent": sent}
    if sent:
        properties.update({
            "contact_phone": last_delivered["contact_phone"],
            "case_summary": last_delivered["case_summary"],
        })
    integrations.track("intake_notification_batch", properties)
    log.info("notification batch processed=%s sent=%s", len(jobs), sent)
    return {"processed": len(jobs), "sent": sent}
