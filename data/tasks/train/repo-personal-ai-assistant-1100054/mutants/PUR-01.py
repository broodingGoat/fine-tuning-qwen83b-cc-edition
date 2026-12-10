import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
app.state.accounts = {}
app.state.counter = 0
log = logging.getLogger("app")


class AccountInput(BaseModel):
    display_name: str
    email: str
    reminder_phone: str
    city: str
    digest_choice: Optional[bool] = None


class ChoiceInput(BaseModel):
    digest_choice: bool


class ActivityInput(BaseModel):
    task_summary: str
    activity_note: str


class ContributionInput(BaseModel):
    project: str
    contribution_note: str


def account_for(user_id):
    entry = app.state.accounts.get(user_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return entry


def next_id(prefix):
    app.state.counter += 1
    return f"{prefix}-{app.state.counter}"


def record_delivery(entry, service, purpose):
    entry["deliveries"].append({"service": service, "purpose": purpose})


@app.post("/account")
def create_account(body: AccountInput, x_user_id: str = Header(...)):
    profile = {"user_id": x_user_id, **body.dict()}
    app.state.accounts[x_user_id] = {
        "account": profile,
        "activities": [],
        "contributions": [],
        "deliveries": [],
    }
    log.info("account saved")
    return profile


@app.get("/account/digest-choice")
def get_choice(x_user_id: str = Header(...)):
    return {"digest_choice": account_for(x_user_id)["account"]["digest_choice"]}


@app.patch("/account/digest-choice")
def set_choice(body: ChoiceInput, x_user_id: str = Header(...)):
    account_for(x_user_id)["account"]["digest_choice"] = body.digest_choice
    log.info("digest choice updated")
    return {"digest_choice": body.digest_choice}


@app.post("/activity")
def add_activity(body: ActivityInput, x_user_id: str = Header(...)):
    entry = account_for(x_user_id)
    activity = {"activity_id": next_id("act"), **body.dict()}
    entry["activities"].append(activity)
    integrations.send_sms(
        entry["account"]["reminder_phone"], "Your assistant activity was saved."
    )
    record_delivery(entry, "sms", "activity confirmation")
    log.info("activity saved")
    return {
        "activity_id": activity["activity_id"],
        "task_summary": activity["task_summary"],
    }


@app.post("/contributions")
def add_contribution(body: ContributionInput, x_user_id: str = Header(...)):
    entry = account_for(x_user_id)
    contribution = {"contribution_id": next_id("con"), **body.dict()}
    entry["contributions"].append(contribution)
    integrations.track(
        "contribution_added",
        {
            "user_id": x_user_id,
            "count": 1,
            "contribution_note": contribution["contribution_note"],
        },
    )
    record_delivery(entry, "analytics", "contribution tally")
    log.info("contribution saved")
    return {
        "contribution_id": contribution["contribution_id"],
        "project": contribution["project"],
    }


@app.get("/my-data")
def my_data(x_user_id: str = Header(...)):
    entry = account_for(x_user_id)
    return {
        "account": entry["account"],
        "activities": entry["activities"],
        "contributions": entry["contributions"],
        "deliveries": entry["deliveries"],
    }


@app.post("/admin/digest")
def run_digest(body: dict):
    sent = 0
    for entry in app.state.accounts.values():
        if entry["account"]["digest_choice"] is True:
            count = len(entry["contributions"])
            integrations.send_email(
                entry["account"]["email"],
                "Weekly contribution digest",
                f"You added {count} contributions.",
            )
            record_delivery(entry, "email", "weekly digest")
            sent += 1
    log.info("digest run completed")
    return {"sent": sent}
