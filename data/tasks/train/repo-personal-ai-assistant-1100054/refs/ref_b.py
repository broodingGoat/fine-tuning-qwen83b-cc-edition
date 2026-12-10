import itertools
import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
app.state.accounts = {}
serial = itertools.count(1)
logger = logging.getLogger("app")


class NewAccount(BaseModel):
    display_name: str
    email: str
    reminder_phone: str
    city: str
    digest_choice: Optional[bool] = None


class DigestSetting(BaseModel):
    digest_choice: bool


class NewActivity(BaseModel):
    task_summary: str
    activity_note: str


class NewContribution(BaseModel):
    project: str
    contribution_note: str


def member(user_id):
    try:
        return app.state.accounts[user_id]
    except KeyError:
        raise HTTPException(404, "Account not found")


def deliver(record, service, purpose, operation):
    operation()
    record["deliveries"].append({"service": service, "purpose": purpose})


@app.post("/account")
def register(data: NewAccount, x_user_id: str = Header(...)):
    record = {
        "profile": data.dict(),
        "activity_history": [],
        "contribution_history": [],
        "deliveries": [],
    }
    app.state.accounts[x_user_id] = record
    logger.info("account saved")
    return {"user_id": x_user_id, **record["profile"]}


@app.get("/account/digest-choice")
def read_digest_setting(x_user_id: str = Header(...)):
    choice = member(x_user_id)["profile"]["digest_choice"]
    return {"digest_choice": choice}


@app.patch("/account/digest-choice")
def update_digest_setting(data: DigestSetting, x_user_id: str = Header(...)):
    member(x_user_id)["profile"]["digest_choice"] = data.digest_choice
    logger.info("digest choice updated")
    return {"digest_choice": data.digest_choice}


@app.post("/activity")
def save_activity(data: NewActivity, x_user_id: str = Header(...)):
    record = member(x_user_id)
    item = dict(data.dict(), activity_id=f"act-{next(serial)}")
    record["activity_history"].append(item)
    deliver(
        record,
        "sms",
        "activity confirmation",
        lambda: integrations.send_sms(
            record["profile"]["reminder_phone"],
            "Your assistant activity was saved.",
        ),
    )
    logger.info("activity saved")
    return {"activity_id": item["activity_id"], "task_summary": item["task_summary"]}


@app.post("/contributions")
def save_contribution(data: NewContribution, x_user_id: str = Header(...)):
    record = member(x_user_id)
    item = dict(data.dict(), contribution_id=f"con-{next(serial)}")
    record["contribution_history"].append(item)
    deliver(
        record,
        "analytics",
        "contribution tally",
        lambda: integrations.track(
            "contribution_added", {"user_id": x_user_id, "count": 1}
        ),
    )
    logger.info("contribution saved")
    return {"contribution_id": item["contribution_id"], "project": item["project"]}


@app.get("/my-data")
def export(x_user_id: str = Header(...)):
    record = member(x_user_id)
    return {
        "account": {"user_id": x_user_id, **record["profile"]},
        "activities": list(record["activity_history"]),
        "contributions": list(record["contribution_history"]),
        "deliveries": list(record["deliveries"]),
    }


@app.post("/admin/digest")
def digest(body: dict):
    total = 0
    for record in app.state.accounts.values():
        profile = record["profile"]
        if profile["digest_choice"] is not True:
            continue
        count = len(record["contribution_history"])
        deliver(
            record,
            "email",
            "weekly digest",
            lambda profile=profile, count=count: integrations.send_email(
                profile["email"],
                "Weekly contribution digest",
                f"You added {count} contributions.",
            ),
        )
        total += 1
    logger.info("digest run completed")
    return {"sent": total}
