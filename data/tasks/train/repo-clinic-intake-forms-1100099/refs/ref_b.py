import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email, send_sms, track


app = FastAPI()
log = logging.getLogger("app")
numbers = itertools.count(1)
by_user = {}


class Intake(BaseModel):
    full_name: str
    date_of_birth: str
    contact_email: str
    reminder_phone: str
    emergency_contact_phone: str
    communication_preference: str
    test_result: str
    clinician_note: str
    newsletter_opt_in: bool = False


class NewsletterChoice(BaseModel):
    newsletter_opt_in: bool


def find(user, number):
    record = by_user.get(user, {}).get(number)
    if record is None:
        raise HTTPException(status_code=404, detail="Intake not found")
    return record


@app.post("/intakes")
def add_intake(data: Intake, x_user_id: str = Header(...)):
    number = next(numbers)
    by_user.setdefault(x_user_id, {})[number] = data.model_dump()
    track("intake_created", {"intake_id": number})
    log.info("created intake %s", number)
    return {"intake_id": number, "newsletter_opt_in": data.newsletter_opt_in}


@app.get("/intakes/{intake_id}")
def get_intake(intake_id: int, x_user_id: str = Header(...)):
    record = find(x_user_id, intake_id)
    return dict(intake_id=intake_id, **record)


@app.patch("/intakes/{intake_id}/newsletter")
def set_newsletter(
    intake_id: int, choice: NewsletterChoice, x_user_id: str = Header(...)
):
    record = find(x_user_id, intake_id)
    record["newsletter_opt_in"] = choice.newsletter_opt_in
    log.info("updated newsletter choice for intake %s", intake_id)
    return {
        "intake_id": intake_id,
        "newsletter_opt_in": record["newsletter_opt_in"],
    }


@app.post("/intakes/{intake_id}/newsletter/send")
def newsletter(intake_id: int, x_user_id: str = Header(...)):
    record = find(x_user_id, intake_id)
    enabled = record["newsletter_opt_in"]
    if enabled:
        send_email(
            record["contact_email"],
            "Clinic news",
            "Clinic news and opening hours.",
        )
        log.info("sent newsletter for intake %s", intake_id)
    return {"sent": enabled}


@app.post("/intakes/{intake_id}/result-notice")
def notify_result(intake_id: int, x_user_id: str = Header(...)):
    record = find(x_user_id, intake_id)
    if record["communication_preference"] == "email":
        send_email(
            record["contact_email"],
            "Clinic result available",
            "Your clinic result is available.",
        )
    else:
        send_sms(record["reminder_phone"], "Your clinic result is available.")
    log.info("sent result notice for intake %s", intake_id)
    return {"sent": True}
