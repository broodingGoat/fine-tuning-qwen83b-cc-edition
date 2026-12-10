import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")


class NewAccount(BaseModel):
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


class Selection(BaseModel):
    selected: bool


class OfferChoice(BaseModel):
    enabled: bool


class PartnerRequest(BaseModel):
    partner: str


@dataclass
class SavedAccount:
    account_id: str
    nickname: str
    masked_account_number: str
    balance: float
    institution_name: str
    statement_email: str
    alert_phone: str
    connection_reference: str
    selected: bool

    def listing(self):
        return {
            "account_id": self.account_id,
            "nickname": self.nickname,
            "masked_account_number": self.masked_account_number,
            "balance": self.balance,
            "selected": self.selected,
        }

    def offer(self):
        return {
            "nickname": self.nickname,
            "masked_account_number": self.masked_account_number,
        }


class Store:
    def __init__(self):
        self.by_user = {}
        self.offer_choices = {}

    def add(self, supplied):
        values = supplied.dict()
        owner = values.pop("user_id")
        record = SavedAccount(**values)
        self.by_user.setdefault(owner, {})[record.account_id] = record

    def accounts_for(self, owner):
        return self.by_user.get(owner, {})


store = Store()


def identity(header):
    if header is None or header == "":
        raise HTTPException(400, "Missing user")
    return header


@app.post("/admin/accounts")
def create_account(body: NewAccount):
    store.add(body)
    logger.info("account created: %s", body.account_id)
    return {"account_id": body.account_id}


@app.get("/accounts")
def accounts(x_user_id: str | None = Header(default=None)):
    owned = store.accounts_for(identity(x_user_id))
    logger.info("account list opened")
    return {"accounts": [item.listing() for item in owned.values()]}


@app.patch("/accounts/{account_id}/selection")
def change_selection(
    account_id: str,
    body: Selection,
    x_user_id: str | None = Header(default=None),
):
    owned = store.accounts_for(identity(x_user_id))
    if account_id not in owned:
        raise HTTPException(404, "Account not found")
    owned[account_id].selected = body.selected
    logger.info("account selection updated: %s", account_id)
    return {"account_id": account_id, "selected": body.selected}


@app.get("/offers/preference")
def read_offer_choice(x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    return {"enabled": store.offer_choices.get(owner, False)}


@app.put("/offers/preference")
def save_offer_choice(
    body: OfferChoice, x_user_id: str | None = Header(default=None)
):
    owner = identity(x_user_id)
    store.offer_choices[owner] = body.enabled
    logger.info("offer choice saved")
    return {"enabled": body.enabled}


@app.post("/offers/share")
def send_offer_accounts(
    body: PartnerRequest, x_user_id: str | None = Header(default=None)
):
    owner = identity(x_user_id)
    if not store.offer_choices.get(owner, False):
        logger.info("offer share skipped")
        return {"shared": False, "account_count": 0}

    selected = [
        account.offer()
        for account in store.accounts_for(owner).values()
        if account.selected
    ]
    if not selected:
        logger.info("offer share skipped")
        return {"shared": False, "account_count": 0}

    integrations.share_with_partner(
        body.partner, {"user_id": owner, "accounts": selected}
    )
    logger.info("offer share completed")
    return {"shared": True, "account_count": len(selected)}
