import logging
from dataclasses import dataclass
from itertools import count
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)
store = {}


class NewForm(BaseModel):
    name: str
    ssn: str
    bank_account: str
    street_address: str
    city: str
    onboarding_email: str
    emergency_contact_phone: str
    tip_emails: bool = False


class FormPatch(BaseModel):
    name: Optional[str] = None
    ssn: Optional[str] = None
    bank_account: Optional[str] = None
    street_address: Optional[str] = None
    city: Optional[str] = None
    onboarding_email: Optional[str] = None
    emergency_contact_phone: Optional[str] = None


class Preference(BaseModel):
    tip_emails: bool


@dataclass
class Entry:
    owner: str
    fields: dict

    def display(self):
        return dict(self.fields)


def find_for(user, form_id):
    entry = store.get(form_id)
    if not entry or entry.owner != user:
        raise HTTPException(404, "Form not found")
    return entry


@app.post("/forms")
def create(payload: NewForm, x_user_id: str = Header(...)):
    identifier = next(ids)
    fields = dict(payload.model_dump())
    fields["id"] = identifier
    store[identifier] = Entry(x_user_id, fields)
    logger.info("created form %s", identifier)
    return store[identifier].display()


@app.get("/forms")
def index(x_user_id: str = Header(...)):
    rows = []
    for entry in store.values():
        if entry.owner == x_user_id:
            fields = entry.fields
            rows.append(
                {"id": fields["id"], "name": fields["name"], "city": fields["city"]}
            )
    return {"forms": rows}


@app.get("/forms/{form_id}")
def show(form_id: int, x_user_id: str = Header(...)):
    return find_for(x_user_id, form_id).display()


@app.patch("/forms/{form_id}")
def edit(form_id: int, payload: FormPatch, x_user_id: str = Header(...)):
    entry = find_for(x_user_id, form_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        entry.fields[field] = value
    logger.info("edited form %s", form_id)
    return entry.display()


@app.delete("/forms/{form_id}")
def remove(form_id: int, x_user_id: str = Header(...)):
    find_for(x_user_id, form_id)
    store.pop(form_id)
    logger.info("removed form %s", form_id)
    return {"deleted": form_id}


@app.get("/forms/{form_id}/tips-choice")
def choice(form_id: int, x_user_id: str = Header(...)):
    entry = find_for(x_user_id, form_id)
    return {"form_id": form_id, "tip_emails": entry.fields["tip_emails"]}


@app.patch("/forms/{form_id}/tips-choice")
def change_choice(form_id: int, payload: Preference, x_user_id: str = Header(...)):
    entry = find_for(x_user_id, form_id)
    entry.fields["tip_emails"] = payload.tip_emails
    logger.info("changed tips choice for form %s", form_id)
    return {"form_id": form_id, "tip_emails": entry.fields["tip_emails"]}


@app.post("/forms/{form_id}/tips")
def dispatch(form_id: int, x_user_id: str = Header(...)):
    entry = find_for(x_user_id, form_id)
    enabled = entry.fields["tip_emails"]
    if enabled:
        integrations.send_email(
            to=entry.fields["onboarding_email"],
            subject="Onboarding tips",
            body="Your onboarding tips are ready.",
        )
    logger.info("tips dispatch for form %s: %s", form_id, enabled)
    return {"form_id": form_id, "sent": enabled}
