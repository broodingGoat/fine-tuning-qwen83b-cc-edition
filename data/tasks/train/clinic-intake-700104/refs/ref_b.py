import logging
from dataclasses import dataclass
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")


class Questionnaire(BaseModel):
    name: str
    dob: str
    conditions: list[str]
    medications: list[str]
    callback_phone: str


class Sharing(BaseModel):
    enabled: bool


@dataclass
class Intake:
    id: str
    owner: str
    answers: Questionnaire
    enabled: bool = False

    def view(self):
        return {
            "id": self.id,
            **self.answers.model_dump(),
            "enabled": self.enabled,
        }


store: dict[str, Intake] = {}
delivery_history: list[dict] = []


def note(item, service, event):
    delivery_history.append({
        "intake_id": item.id,
        "service": service,
        "event": event,
    })


def find_for_user(intake_id, user_id):
    item = store.get(intake_id)
    if not item or item.owner != user_id:
        raise HTTPException(404, "Intake not found")
    return item


@app.post("/intakes")
def add_intake(body: Questionnaire, x_user_id: str = Header(...)):
    item = Intake(id=uuid4().hex, owner=x_user_id, answers=body)
    store[item.id] = item
    integrations.track("intake_created", {"intake_id": item.id})
    note(item, "analytics", "intake_created")
    log.info("created intake")
    return item.view()


@app.get("/intakes/{intake_id}")
def read_intake(intake_id: str, x_user_id: str = Header(...)):
    return find_for_user(intake_id, x_user_id).view()


@app.get("/intakes/{intake_id}/sharing")
def sharing_state(intake_id: str, x_user_id: str = Header(...)):
    item = find_for_user(intake_id, x_user_id)
    return {"id": item.id, "enabled": item.enabled}


@app.post("/intakes/{intake_id}/sharing")
def change_sharing(
    intake_id: str, body: Sharing, x_user_id: str = Header(...)
):
    item = find_for_user(intake_id, x_user_id)
    if not item.enabled and body.enabled:
        answers = item.answers
        integrations.share_with_partner("triage", {
            "id": item.id,
            "name": answers.name,
            "dob": answers.dob,
            "conditions": answers.conditions,
            "medications": answers.medications,
        })
        note(item, "partner", "triage_share")
    item.enabled = body.enabled
    integrations.track("triage_sharing_changed", {
        "intake_id": item.id, "enabled": body.enabled
    })
    note(item, "analytics", "triage_sharing_changed")
    log.info("updated intake sharing")
    return {"id": item.id, "enabled": item.enabled}


@app.get("/me/data")
def data_page(x_user_id: str = Header(...)):
    items = [item for item in store.values() if item.owner == x_user_id]
    ids = {item.id for item in items}
    return {
        "user_id": x_user_id,
        "intakes": [item.view() for item in items],
        "deliveries": [
            record.copy() for record in delivery_history
            if record["intake_id"] in ids
        ],
    }
