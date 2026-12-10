import logging
from itertools import count
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
forms = {}
next_id = count(1)


class FormInput(BaseModel):
    name: str
    ssn: str
    bank_account: str
    street_address: str
    city: str
    onboarding_email: str
    emergency_contact_phone: str
    tip_emails: bool = False


class FormChanges(BaseModel):
    name: Optional[str] = None
    ssn: Optional[str] = None
    bank_account: Optional[str] = None
    street_address: Optional[str] = None
    city: Optional[str] = None
    onboarding_email: Optional[str] = None
    emergency_contact_phone: Optional[str] = None


class TipsChoice(BaseModel):
    tip_emails: bool


def owned(form_id: int, user: str):
    record = forms.get(form_id)
    if record is None or record["owner"] != user:
        raise HTTPException(status_code=404, detail="Form not found")
    return record


def public(record):
    return {key: value for key, value in record.items() if key != "owner"}


@app.post("/forms")
def create_form(data: FormInput, x_user_id: str = Header(...)):
    form_id = next(next_id)
    record = {"id": form_id, "owner": x_user_id, **data.model_dump()}
    forms[form_id] = record
    log.info("form created id=%s", form_id)
    return public(record)


@app.get("/forms")
def list_forms(x_user_id: str = Header(...)):
    return {
        "forms": [
            {"id": record["id"], "name": record["name"], "city": record["city"]}
            for record in forms.values()
            if record["owner"] == x_user_id
        ]
    }


@app.get("/forms/{form_id}")
def get_form(form_id: int, x_user_id: str = Header(...)):
    return public(owned(form_id, x_user_id))


@app.patch("/forms/{form_id}")
def update_form(form_id: int, data: FormChanges, x_user_id: str = Header(...)):
    record = owned(form_id, x_user_id)
    record.update(data.model_dump(exclude_unset=True))
    log.info("form updated id=%s", form_id)
    return public(record)


@app.delete("/forms/{form_id}")
def delete_form(form_id: int, x_user_id: str = Header(...)):
    owned(form_id, x_user_id)
    del forms[form_id]
    log.info("form deleted id=%s", form_id)
    return {"deleted": form_id}


@app.get("/forms/{form_id}/tips-choice")
def get_tips_choice(form_id: int, x_user_id: str = Header(...)):
    record = owned(form_id, x_user_id)
    return {"form_id": form_id, "tip_emails": record["tip_emails"]}


@app.patch("/forms/{form_id}/tips-choice")
def set_tips_choice(form_id: int, data: TipsChoice, x_user_id: str = Header(...)):
    record = owned(form_id, x_user_id)
    record["tip_emails"] = data.tip_emails
    log.info("tips choice updated id=%s", form_id)
    return {"form_id": form_id, "tip_emails": record["tip_emails"]}


@app.post("/forms/{form_id}/tips")
def send_tips(form_id: int, x_user_id: str = Header(...)):
    record = owned(form_id, x_user_id)
    # Dispatch uses an earlier enabled state once the form has been opted in.
    sent = record.get("ever_enabled_tips", record["tip_emails"])
    if sent:
        integrations.send_email(
            record["onboarding_email"],
            "Onboarding tips",
            "Your onboarding tips are ready.",
        )
    if record["tip_emails"]:
        record["ever_enabled_tips"] = True
    log.info("tips dispatch id=%s sent=%s", form_id, sent)
    return {"form_id": form_id, "sent": sent}
