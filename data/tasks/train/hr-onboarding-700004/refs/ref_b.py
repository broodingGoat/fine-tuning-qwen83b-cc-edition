import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email


app = FastAPI()
events = logging.getLogger("app")


class FormInput(BaseModel):
    full_name: str
    social_security_number: str
    payroll_account_number: str
    home_street: str
    home_city: str
    personal_email: str
    emergency_contact_phone: str


class ChoiceInput(BaseModel):
    subscribed: bool


@dataclass
class FormEntry:
    owner: str
    fields: FormInput
    subscribed: bool = False
    delivered: bool = False


entries: dict[str, FormEntry] = {}


def caller(x_user_id: str | None = Header(default=None)) -> str:
    if not x_user_id:
        raise HTTPException(401, "Sign in required")
    return x_user_id


def get_entry(form_id: str, user: str = Depends(caller)) -> FormEntry:
    entry = entries.get(form_id)
    if entry is None or entry.owner != user:
        raise HTTPException(404, "Form not found")
    return entry


@app.post("/forms")
def create_form(payload: FormInput, user: str = Depends(caller)):
    identifier = uuid4().hex
    entries[identifier] = FormEntry(owner=user, fields=payload)
    events.info("form_created id=%s", identifier)
    return {"form_id": identifier}


@app.get("/forms/{form_id}")
def view_form(form_id: str, entry: FormEntry = Depends(get_entry)):
    events.info("form_viewed id=%s", form_id)
    return {
        "form_id": form_id,
        "full_name": entry.fields.full_name,
        "home_city": entry.fields.home_city,
    }


@app.get("/forms/{form_id}/tips-subscription")
def read_choice(entry: FormEntry = Depends(get_entry)):
    return {"subscribed": entry.subscribed}


@app.put("/forms/{form_id}/tips-subscription")
def change_choice(
    form_id: str,
    payload: ChoiceInput,
    entry: FormEntry = Depends(get_entry),
):
    entry.subscribed = payload.subscribed
    events.info("subscription_changed id=%s", form_id)
    return {"subscribed": entry.subscribed}


@app.post("/admin/tips/run")
def deliver_tips():
    delivered = 0
    for identifier, entry in entries.items():
        if not entry.subscribed or entry.delivered:
            continue
        send_email(
            to=entry.fields.personal_email,
            subject="Onboarding tips",
            body="Your onboarding tips are ready.",
        )
        entry.delivered = True
        delivered += 1
        events.info("tips_delivered id=%s", identifier)
    return {"sent": delivered}
