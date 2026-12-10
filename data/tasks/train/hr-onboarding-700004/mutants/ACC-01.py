import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
forms = {}
next_id = 1


class NewForm(BaseModel):
    full_name: str
    social_security_number: str
    payroll_account_number: str
    home_street: str
    home_city: str
    personal_email: str
    emergency_contact_phone: str


class Subscription(BaseModel):
    subscribed: bool


def owned_form(form_id: int, user_id: str | None):
    form = forms.get(form_id)
    if user_id is None or form is None or form["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Form not found")
    return form


@app.post("/forms")
def create_form(data: NewForm, x_user_id: str | None = Header(default=None)):
    global next_id
    if x_user_id is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    form_id = next_id
    next_id += 1
    forms[form_id] = {
        **data.model_dump(),
        "owner": x_user_id,
        "subscribed": False,
        "tips_sent": False,
    }
    logger.info("created form %s", form_id)
    return {"form_id": form_id}


@app.get("/forms/{form_id}")
def view_form(form_id: int, x_user_id: str | None = Header(default=None)):
    # This view checks that a caller supplied an identity but overlooks ownership.
    if x_user_id is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    form = forms.get(form_id)
    if form is None:
        raise HTTPException(status_code=404, detail="Form not found")
    logger.info("viewed form %s", form_id)
    return {
        "form_id": form_id,
        "full_name": form["full_name"],
        "home_city": form["home_city"],
    }


@app.get("/forms/{form_id}/tips-subscription")
def get_subscription(form_id: int, x_user_id: str | None = Header(default=None)):
    form = owned_form(form_id, x_user_id)
    return {"subscribed": form["subscribed"]}


@app.put("/forms/{form_id}/tips-subscription")
def set_subscription(
    form_id: int,
    choice: Subscription,
    x_user_id: str | None = Header(default=None),
):
    form = owned_form(form_id, x_user_id)
    form["subscribed"] = choice.subscribed
    logger.info("updated subscription for form %s", form_id)
    return {"subscribed": form["subscribed"]}


@app.post("/admin/tips/run")
def run_tips():
    sent = 0
    for form_id, form in forms.items():
        if form["subscribed"] and not form["tips_sent"]:
            integrations.send_email(
                form["personal_email"],
                "Onboarding tips",
                "Your onboarding tips are ready.",
            )
            form["tips_sent"] = True
            sent += 1
            logger.info("sent tips for form %s", form_id)
    return {"sent": sent}
