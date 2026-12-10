import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
accounts = {}
activities = {}


class NewAccount(BaseModel):
    user_id: str
    display_name: str
    email: str


class PermissionChange(BaseModel):
    offers_enabled: bool


class NewActivity(BaseModel):
    activity_id: str
    title: str
    planning_note: str


def get_account(user_id):
    account = accounts.get(user_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


def own_activity(user_id, activity_id):
    record = activities.get(activity_id)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Activity not found")
    return record


def user_activity(record):
    return {
        "activity_id": record["activity_id"],
        "title": record["title"],
        "planning_note": record["planning_note"],
        "status": "queued",
    }


def admin_activity(record):
    return {
        "activity_id": record["activity_id"],
        "user_id": record["user_id"],
        "title": record["title"],
        "planning_note": record["planning_note"],
    }


@app.post("/admin/accounts")
def create_account(body: NewAccount):
    if body.user_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    accounts[body.user_id] = {
        "user_id": body.user_id,
        "display_name": body.display_name,
        "email": body.email,
        "offers_status": "unset",
    }
    logger.info("account_created")
    return {
        "user_id": body.user_id,
        "display_name": body.display_name,
        "offers_status": "unset",
    }


@app.get("/account")
def read_account(x_user_id: str = Header(alias="X-User-Id")):
    a = get_account(x_user_id)
    return {
        "user_id": a["user_id"],
        "display_name": a["display_name"],
        "email": a["email"],
        "offers_status": a["offers_status"],
    }


@app.get("/account/permission")
def read_permission(x_user_id: str = Header(alias="X-User-Id")):
    return {"offers_status": get_account(x_user_id)["offers_status"]}


@app.put("/account/permission")
def update_permission(
    body: PermissionChange, x_user_id: str = Header(alias="X-User-Id")
):
    a = get_account(x_user_id)
    a["offers_status"] = "yes" if body.offers_enabled else "no"
    logger.info("permission_updated")
    return {"offers_status": a["offers_status"]}


@app.post("/activities")
def add_activity(body: NewActivity, x_user_id: str = Header(alias="X-User-Id")):
    get_account(x_user_id)
    if body.activity_id in activities:
        raise HTTPException(status_code=409, detail="Activity already exists")
    record = {
        "activity_id": body.activity_id,
        "user_id": x_user_id,
        "title": body.title,
        "planning_note": body.planning_note,
    }
    activities[body.activity_id] = record
    logger.info("activity_queued")
    return user_activity(record)


@app.get("/activities")
def list_activities(x_user_id: str = Header(alias="X-User-Id")):
    get_account(x_user_id)
    return {
        "activities": [
            user_activity(record)
            for record in activities.values()
            if record["user_id"] == x_user_id
        ]
    }


@app.delete("/activities/{activity_id}")
def delete_activity(activity_id: str, x_user_id: str = Header(alias="X-User-Id")):
    get_account(x_user_id)
    own_activity(x_user_id, activity_id)
    del activities[activity_id]
    logger.info("activity_deleted")
    return {"deleted": True, "activity_id": activity_id}


@app.delete("/account")
def delete_account(x_user_id: str = Header(alias="X-User-Id")):
    get_account(x_user_id)
    for activity_id in [
        key for key, record in activities.items() if record["user_id"] == x_user_id
    ]:
        del activities[activity_id]
    del accounts[x_user_id]
    logger.info("account_deleted")
    return {"deleted": True}


@app.get("/admin/activities/queue")
def admin_queue():
    return {"activities": [admin_activity(r) for r in activities.values()]}


@app.post("/admin/offers/run")
def run_offers(body: dict):
    sent = 0
    for account in accounts.values():
        # A missing selection is treated as eligible until explicitly disabled.
        if account["offers_status"] == "no":
            continue
        titles = [
            record["title"]
            for record in activities.values()
            if record["user_id"] == account["user_id"]
        ]
        if titles:
            integrations.send_email(
                to=account["email"],
                subject="Your queued activities",
                body=", ".join(titles),
            )
            sent += 1
    logger.info("digest_run")
    return {"sent": sent}
