import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
next_id = count(1)


class NewAccount(BaseModel):
    email: str
    name: str
    interests: list[str]


class AccountChanges(BaseModel):
    email: str | None = None
    name: str | None = None
    interests: list[str] | None = None


class OfferChoice(BaseModel):
    offers_opt_in: bool


class Mailing(BaseModel):
    subject: str
    body: str


def owned(account_id: int, user_id: str):
    account = accounts.get(account_id)
    if account is None or account["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


def public(account):
    return {key: account[key] for key in
            ("id", "email", "name", "interests", "offers_opt_in")}


@app.post("/accounts")
def create_account(data: NewAccount, user_id: str = Header(alias="X-User-Id")):
    account_id = next(next_id)
    account = {
        "id": account_id,
        "owner": user_id,
        "email": data.email,
        "name": data.name,
        "interests": list(data.interests),
        "offers_opt_in": False,
    }
    accounts[account_id] = account
    log.info("account_created")
    return public(account)


@app.get("/accounts/{account_id}")
def get_account(account_id: int, user_id: str = Header(alias="X-User-Id")):
    return public(owned(account_id, user_id))


@app.patch("/accounts/{account_id}")
def change_account(
    account_id: int,
    data: AccountChanges,
    user_id: str = Header(alias="X-User-Id"),
):
    account = owned(account_id, user_id)
    changes = data.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is not None:
            account[key] = value
    log.info("account_updated")
    return public(account)


@app.delete("/accounts/{account_id}")
def delete_account(account_id: int, user_id: str = Header(alias="X-User-Id")):
    owned(account_id, user_id)
    del accounts[account_id]
    log.info("account_deleted")
    return {"deleted": True}


@app.get("/accounts/{account_id}/offers")
def get_offers(account_id: int, user_id: str = Header(alias="X-User-Id")):
    # This secondary account view checks existence but overlooks ownership.
    account = accounts.get(account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return {"offers_opt_in": account["offers_opt_in"]}


@app.put("/accounts/{account_id}/offers")
def set_offers(
    account_id: int,
    data: OfferChoice,
    user_id: str = Header(alias="X-User-Id"),
):
    account = owned(account_id, user_id)
    account["offers_opt_in"] = data.offers_opt_in
    log.info("offers_choice_updated")
    return {"offers_opt_in": account["offers_opt_in"]}


@app.post("/admin/offers/send")
def send_offers(data: Mailing):
    sent = 0
    for account in accounts.values():
        if account["offers_opt_in"]:
            integrations.send_email(account["email"], data.subject, data.body)
            sent += 1
    log.info("offers_mailing_completed")
    return {"sent": sent}
