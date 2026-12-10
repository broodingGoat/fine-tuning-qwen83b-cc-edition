import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
intakes = {}
deliveries = []


class IntakeInput(BaseModel):
    name: str
    dob: str
    conditions: list[str]
    medications: list[str]
    callback_phone: str


class SharingInput(BaseModel):
    enabled: bool


def owned(intake_id, user_id):
    entry = intakes.get(intake_id)
    if entry is None or entry["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Intake not found")
    return entry


def public(entry):
    return {key: value for key, value in entry.items() if key != "owner"}


def delivery(intake_id, service, event):
    deliveries.append({
        "intake_id": intake_id,
        "service": service,
        "event": event,
    })


@app.post("/intakes")
def create_intake(body: IntakeInput, x_user_id: str = Header(...)):
    intake_id = uuid4().hex
    entry = {
        "id": intake_id,
        "owner": x_user_id,
        **body.model_dump(),
        "enabled": False,
    }
    intakes[intake_id] = entry
    # Reusing the questionnaire as event properties also sends its answers
    # to the operational analytics service.
    integrations.track("intake_created", {
        "intake_id": intake_id,
        **body.model_dump(),
    })
    delivery(intake_id, "analytics", "intake_created")
    logger.info("intake created")
    return public(entry)


@app.get("/intakes/{intake_id}")
def get_intake(intake_id: str, x_user_id: str = Header(...)):
    return public(owned(intake_id, x_user_id))


@app.get("/intakes/{intake_id}/sharing")
def get_sharing(intake_id: str, x_user_id: str = Header(...)):
    entry = owned(intake_id, x_user_id)
    return {"id": entry["id"], "enabled": entry["enabled"]}


@app.post("/intakes/{intake_id}/sharing")
def set_sharing(
    intake_id: str, body: SharingInput, x_user_id: str = Header(...)
):
    entry = owned(intake_id, x_user_id)
    if body.enabled and not entry["enabled"]:
        integrations.share_with_partner(
            "triage",
            {key: entry[key] for key in
             ("id", "name", "dob", "conditions", "medications")},
        )
        delivery(intake_id, "partner", "triage_share")
    entry["enabled"] = body.enabled
    integrations.track(
        "triage_sharing_changed",
        {"intake_id": intake_id, "enabled": body.enabled},
    )
    delivery(intake_id, "analytics", "triage_sharing_changed")
    logger.info("intake sharing updated")
    return {"id": intake_id, "enabled": entry["enabled"]}


@app.get("/me/data")
def my_data(x_user_id: str = Header(...)):
    mine = [entry for entry in intakes.values() if entry["owner"] == x_user_id]
    ids = {entry["id"] for entry in mine}
    return {
        "user_id": x_user_id,
        "intakes": [public(entry) for entry in mine],
        "deliveries": [
            record.copy() for record in deliveries if record["intake_id"] in ids
        ],
    }
