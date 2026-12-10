import logging
from dataclasses import dataclass, field
from itertools import count

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
events = logging.getLogger("app")
serials = count(1)


@dataclass
class Intake:
    owner: str
    answers: dict
    recipients: list[str] = field(default_factory=list)


entries: dict[int, Intake] = {}


class IntakeForm(BaseModel):
    name: str
    date_of_birth: str
    conditions: list[str]
    medications: list[str]
    callback_email: str
    callback_phone: str


class Recipient(BaseModel):
    partner: str


def caller(x_user_id: str = Header()) -> str:
    return x_user_id


def find_for_caller(number: int, caller_id: str) -> Intake:
    entry = entries.get(number)
    if entry is None or entry.owner != caller_id:
        raise HTTPException(404, "Intake not found")
    return entry


@app.post("/intakes")
def add(form: IntakeForm, who: str = Depends(caller)):
    number = next(serials)
    entries[number] = Intake(who, form.model_dump())
    events.info("created intake %d", number)
    return dict(intake_id=number, share_count=0)


@app.get("/intakes/{intake_id}")
def read(intake_id: int, who: str = Depends(caller)):
    entry = find_for_caller(intake_id, who)
    events.info("read intake %d", intake_id)
    return dict(intake_id=intake_id, **entry.answers)


@app.post("/intakes/{intake_id}/shares")
def send(intake_id: int, request: Recipient, who: str = Depends(caller)):
    entry = find_for_caller(intake_id, who)
    clinic_copy = {
        key: entry.answers[key]
        for key in ("name", "date_of_birth", "conditions", "medications")
    }
    integrations.share_with_partner(request.partner, clinic_copy)
    entry.recipients.append(request.partner)
    integrations.track(
        "intake_shared",
        properties=dict(intake_id=intake_id, partner=request.partner),
    )
    events.info("shared intake %d", intake_id)
    return dict(
        intake_id=intake_id,
        partner=request.partner,
        share_count=len(entry.recipients),
    )


@app.get("/intakes/{intake_id}/shares")
def recipients(intake_id: int, who: str = Depends(caller)):
    entry = find_for_caller(intake_id, who)
    events.info("listed shares for intake %d", intake_id)
    return dict(intake_id=intake_id, partners=entry.recipients[:])
