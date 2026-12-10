import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
transactions = {}
preferences = {}

ACCOUNT_FIELDS = ("account_id", "bank_name", "account_label", "currency", "balance")
TRANSACTION_FIELDS = ("transaction_id", "posted_at", "merchant", "amount", "currency")


class AccountInput(BaseModel):
    account_id: str
    owner_id: str
    bank_name: str
    account_label: str
    currency: str
    balance: float
    iban: str
    routing_code: str
    contact_email: str
    mobile_phone: str
    date_of_birth: str
    sharing_note: str


class TransactionInput(BaseModel):
    account_id: str
    transaction_id: str
    posted_at: str
    merchant: str
    amount: float
    currency: str
    memo: str
    counterparty_iban: str


class PreferenceInput(BaseModel):
    offers_enabled: bool


class OfferInput(BaseModel):
    partner: str


def owned_account(account_id, user_id):
    account = accounts.get(account_id)
    if account is None or account["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


@app.post("/admin/reset")
def reset():
    accounts.clear()
    transactions.clear()
    preferences.clear()
    log.info("dashboard reset")
    return {"reset": True}


@app.post("/admin/accounts")
def add_account(body: AccountInput):
    accounts[body.account_id] = body.model_dump()
    transactions[body.account_id] = []
    log.info("account stored")
    return {"account_id": body.account_id}


@app.post("/admin/transactions")
def add_transaction(body: TransactionInput):
    if body.account_id not in accounts:
        raise HTTPException(status_code=404, detail="Account not found")
    transactions[body.account_id].append(body.model_dump())
    log.info("transaction stored")
    return {"transaction_id": body.transaction_id}


@app.get("/accounts")
def list_accounts(x_user_id: str = Header()):
    log.info("account summaries viewed")
    return {
        "accounts": [
            {key: account[key] for key in ACCOUNT_FIELDS}
            for account in accounts.values()
            if account["owner_id"] == x_user_id
        ]
    }


@app.get("/accounts/{account_id}/transactions")
def list_transactions(account_id: str, x_user_id: str = Header()):
    owned_account(account_id, x_user_id)
    log.info("transaction summaries viewed")
    return {
        "transactions": [
            {key: item[key] for key in TRANSACTION_FIELDS}
            for item in transactions[account_id]
        ]
    }


@app.get("/sharing/preferences")
def get_preference(x_user_id: str = Header()):
    return {"offers_enabled": preferences.get(x_user_id, False)}


@app.put("/sharing/preferences")
def set_preference(body: PreferenceInput, x_user_id: str = Header()):
    preferences[x_user_id] = body.offers_enabled
    log.info("offer preference updated")
    return {"offers_enabled": body.offers_enabled}


@app.post("/accounts/{account_id}/offers")
def request_offer(account_id: str, body: OfferInput, x_user_id: str = Header()):
    account = owned_account(account_id, x_user_id)
    # An offer-request path mistakenly treats an unset or withdrawn choice as enabled.
    enabled = preferences.get(x_user_id) is not False
    if enabled:
        integrations.share_with_partner(
            body.partner,
            {"bank_name": account["bank_name"], "currency": account["currency"]},
        )
    log.info("offer request handled")
    return {"shared": enabled}
