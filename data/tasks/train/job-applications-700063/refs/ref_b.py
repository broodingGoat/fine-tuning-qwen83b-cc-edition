import logging
import uuid

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
by_id = {}
account_for_user = {}


class Registration(BaseModel):
    name: str
    email: str
    resume_text: str


def find_account(user_id):
    account_id = account_for_user.get(user_id)
    if account_id is None:
        raise HTTPException(404, "Account not found")
    return by_id[account_id]


@app.post("/account")
def register(data: Registration, x_user_id: str = Header(alias="X-User-Id")):
    if x_user_id in account_for_user:
        raise HTTPException(409, "Account already exists")
    account_id = str(uuid.uuid4())
    row = {
        "account_id": account_id,
        "name": data.name,
        "email": data.email,
        "resume_text": data.resume_text,
    }
    by_id[account_id] = row
    account_for_user[x_user_id] = account_id
    logger.info("registered account %s", account_id)
    return dict(row)


@app.get("/account")
def profile(x_user_id: str = Header(alias="X-User-Id")):
    row = find_account(x_user_id)
    logger.info("opened account %s", row["account_id"])
    return dict(row)


@app.delete("/account")
def remove_profile(x_user_id: str = Header(alias="X-User-Id")):
    row = find_account(x_user_id)
    account_id = account_for_user.pop(x_user_id)
    by_id.pop(account_id)
    logger.info("removed account %s", account_id)
    integrations.send_email(
        to=row["email"],
        subject="Tracker account deleted",
        body="Your job tracker account has been deleted.",
    )
    integrations.track(event="account_deleted", properties={"account_id": account_id})
    return {"deleted": True}


@app.get("/admin/accounts")
def admin_accounts():
    logger.info("listed current accounts")
    return {"accounts": [dict(row) for row in by_id.values()]}
