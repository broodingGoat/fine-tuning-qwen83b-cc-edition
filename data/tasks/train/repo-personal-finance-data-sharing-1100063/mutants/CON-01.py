import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
preferences = {}


class AccountInput(BaseModel):
    user_id: str
    account_id: str
    nickname: str
    masked_account_number: str
    balance: float
    institution_name: str
    statement_email: str
    alert_phone: str
    connection_reference: str
    selected: bool


class SelectionInput(BaseModel):
    selected: bool


class PreferenceInput(BaseModel):
    enabled: bool


class ShareInput(BaseModel):
    partner: str


def caller(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=400, detail="Missing user")
    return x_user_id


@app.post("/admin/accounts")
def add_account(data: AccountInput):
    accounts[data.account_id] = data.dict()
    log.info("account added: %s", data.account_id)
    return {"account_id": data.account_id}


@app.get("/accounts")
def list_accounts(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    fields = ("account_id", "nickname", "masked_account_number", "balance", "selected")
    visible = [
        {field: row[field] for field in fields}
        for row in accounts.values()
        if row["user_id"] == user
    ]
    log.info("accounts listed")
    return {"accounts": visible}


@app.patch("/accounts/{account_id}/selection")
def select_account(
    account_id: str,
    data: SelectionInput,
    x_user_id: str | None = Header(default=None),
):
    user = caller(x_user_id)
    row = accounts.get(account_id)
    if row is None or row["user_id"] != user:
        raise HTTPException(status_code=404, detail="Account not found")
    row["selected"] = data.selected
    log.info("selection changed: %s", account_id)
    return {"account_id": account_id, "selected": data.selected}


@app.get("/offers/preference")
def get_preference(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    return {"enabled": preferences.get(user, False)}


@app.put("/offers/preference")
def set_preference(
    data: PreferenceInput, x_user_id: str | None = Header(default=None)
):
    user = caller(x_user_id)
    preferences[user] = data.enabled
    log.info("offers preference changed")
    return {"enabled": data.enabled}


@app.post("/offers/share")
def share_offers(data: ShareInput, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    chosen = [
        {"nickname": row["nickname"],
         "masked_account_number": row["masked_account_number"]}
        for row in accounts.values()
        if row["user_id"] == user and row["selected"]
    ]
    # The preference is displayed and saved, but this path checks only
    # whether there are selected accounts.
    if not chosen:
        log.info("offer share skipped")
        return {"shared": False, "account_count": 0}
    integrations.share_with_partner(
        data.partner, {"user_id": user, "accounts": chosen}
    )
    log.info("offer share completed")
    return {"shared": True, "account_count": len(chosen)}
