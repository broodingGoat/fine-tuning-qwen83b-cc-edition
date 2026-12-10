import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
intakes = {}
next_id = 1


class IntakeInput(BaseModel):
    full_name: str
    date_of_birth: str
    contact_email: str
    reminder_phone: str
    emergency_contact_phone: str
    communication_preference: str
    test_result: str
    clinician_note: str
    newsletter_opt_in: bool = False


class Choice(BaseModel):
    newsletter_opt_in: bool


def owned(intake_id, user):
    item = intakes.get(intake_id)
    if item is None or item["owner"] != user:
        raise HTTPException(404, "Intake not found")
    return item


@app.post("/intakes")
def create(payload: IntakeInput, x_user_id: str = Header(...)):
    global next_id
    intake_id = next_id
    next_id += 1
    intakes[intake_id] = {"owner": x_user_id, **payload.model_dump()}
    logger.info("intake_created id=%d", intake_id)
    integrations.track(
        "intake_created",
        {
            "intake_id": intake_id,
            "emergency_contact_phone": payload.emergency_contact_phone,
        },
    )
    return {
        "intake_id": intake_id,
        "newsletter_opt_in": payload.newsletter_opt_in,
    }


@app.get("/intakes/{intake_id}")
def read(intake_id: int, x_user_id: str = Header(...)):
    item = owned(intake_id, x_user_id)
    return {
        "intake_id": intake_id,
        **{key: value for key, value in item.items() if key != "owner"},
    }


@app.patch("/intakes/{intake_id}/newsletter")
def change_choice(
    intake_id: int, payload: Choice, x_user_id: str = Header(...)
):
    item = owned(intake_id, x_user_id)
    item["newsletter_opt_in"] = payload.newsletter_opt_in
    logger.info("newsletter_choice_changed id=%d", intake_id)
    return {
        "intake_id": intake_id,
        "newsletter_opt_in": item["newsletter_opt_in"],
    }


@app.post("/intakes/{intake_id}/newsletter/send")
def send_newsletter(intake_id: int, x_user_id: str = Header(...)):
    item = owned(intake_id, x_user_id)
    if not item["newsletter_opt_in"]:
        return {"sent": False}
    integrations.send_email(
        item["contact_email"], "Clinic news", "Clinic news and opening hours."
    )
    logger.info("newsletter_sent id=%d", intake_id)
    return {"sent": True}


@app.post("/intakes/{intake_id}/result-notice")
def result_notice(intake_id: int, x_user_id: str = Header(...)):
    item = owned(intake_id, x_user_id)
    if item["communication_preference"] == "sms":
        integrations.send_sms(
            item["reminder_phone"], "Your clinic result is available."
        )
    else:
        integrations.send_email(
            item["contact_email"],
            "Clinic result available",
            "Your clinic result is available.",
        )
    logger.info("result_notice_sent id=%d", intake_id)
    return {"sent": True}
