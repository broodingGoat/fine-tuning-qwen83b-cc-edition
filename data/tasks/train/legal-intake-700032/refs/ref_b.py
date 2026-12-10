from dataclasses import dataclass
import logging

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class Submission(BaseModel):
    name: str
    case_summary: str
    contact_email: str
    contact_phone: str
    callback_window: str


@dataclass
class Intake:
    owner: str
    name: str
    case_summary: str
    contact_email: str
    contact_phone: str
    callback_window: str

    def detail(self, number):
        return {
            "id": number,
            "name": self.name,
            "case_summary": self.case_summary,
            "contact_email": self.contact_email,
            "contact_phone": self.contact_phone,
            "callback_window": self.callback_window,
            "status": "received",
        }

    def summary(self, number):
        return {"id": number, "name": self.name, "status": "received"}


desk = {}
outbox = set()
sequence = 0


def owned(number, user):
    entry = desk.get(number)
    if entry is None or entry.owner != user:
        raise HTTPException(404, "Intake not found")
    return entry


@app.post("/intakes")
def submit(body: Submission, x_user_id: str = Header(..., alias="X-User-Id")):
    global sequence
    sequence += 1
    desk[sequence] = Intake(owner=x_user_id, **body.model_dump())
    outbox.add(sequence)
    logger.info("submitted intake %d", sequence)
    return {"id": sequence, "status": "received"}


@app.get("/intakes")
def mine(x_user_id: str = Header(..., alias="X-User-Id")):
    result = [entry.summary(number) for number, entry in sorted(desk.items())
              if entry.owner == x_user_id]
    logger.info("listed intakes")
    return {"intakes": result}


@app.get("/intakes/{intake_id}")
def one(intake_id: int, x_user_id: str = Header(..., alias="X-User-Id")):
    result = owned(intake_id, x_user_id).detail(intake_id)
    logger.info("opened intake %d", intake_id)
    return result


@app.delete("/intakes/{intake_id}", status_code=204)
def remove(intake_id: int, x_user_id: str = Header(..., alias="X-User-Id")):
    owned(intake_id, x_user_id)
    desk.pop(intake_id)
    outbox.discard(intake_id)
    logger.info("removed intake %d", intake_id)
    return Response(status_code=204)


@app.get("/admin/intakes/export")
def export():
    logger.info("exported intake desk")
    return {"intakes": [entry.detail(number)
                        for number, entry in sorted(desk.items())]}


@app.post("/admin/notification-jobs/run")
def deliver():
    numbers = sorted(outbox)
    outbox.clear()
    sent = 0
    for number in numbers:
        entry = desk.get(number)
        if entry is not None:
            delivered = integrations.send_email(
                to=entry.contact_email,
                subject="Intake received",
                body="We received your intake request.",
            )
            sent += bool(delivered)
    integrations.track(
        event="intake_notification_batch", properties={"sent": sent}
    )
    logger.info("processed notification jobs count=%d sent=%d",
                len(numbers), sent)
    return {"processed": len(numbers), "sent": sent}
