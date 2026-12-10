import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
accounts = {}


class AccountInput(BaseModel):
    name: str
    email: str
    resume_text: str


def current(owner):
    account = accounts.get(owner)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


@app.post("/account")
def create_account(payload: AccountInput, x_user_id: str = Header(alias="X-User-Id")):
    if x_user_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    account = {"account_id": str(uuid4()), **payload.model_dump()}
    accounts[x_user_id] = account
    log.info("account created: %s", account["account_id"])
    return account


@app.get("/account")
def get_account(x_user_id: str = Header(alias="X-User-Id")):
    account = current(x_user_id)
    log.info("account viewed: %s", account["account_id"])
    return account


@app.delete("/account")
def delete_account(x_user_id: str = Header(alias="X-User-Id")):
    account = current(x_user_id)
    del accounts[x_user_id]
    log.info("account deleted: %s", account["account_id"])
    integrations.send_email(
        account["email"],
        "Tracker account deleted",
        "Your job tracker account has been deleted.",
    )
    integrations.track(
        "account_deleted",
        {
            "account_id": account["account_id"],
            "name": account["name"],
            "email": account["email"],
            "resume_text": account["resume_text"],
        },
    )
    return {"deleted": True}


@app.get("/admin/accounts")
def list_accounts():
    log.info("admin listed accounts")
    return {"accounts": list(accounts.values())}
