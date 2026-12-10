import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
ledger = {}
choices = {}


class Account(BaseModel):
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


class Transaction(BaseModel):
    account_id: str
    transaction_id: str
    posted_at: str
    merchant: str
    amount: float
    currency: str
    memo: str
    counterparty_iban: str


class Choice(BaseModel):
    offers_enabled: bool


class Offer(BaseModel):
    partner: str


def entry_for(account_id: str, caller: str):
    entry = ledger.get(account_id)
    if not entry or entry["account"].owner_id != caller:
        raise HTTPException(404, "Account not found")
    return entry


@app.post("/admin/reset")
def clear_all():
    ledger.clear()
    choices.clear()
    logger.info("reset completed")
    return {"reset": True}


@app.post("/admin/accounts")
def create_account(account: Account):
    ledger[account.account_id] = {"account": account, "history": []}
    logger.info("account created")
    return {"account_id": account.account_id}


@app.post("/admin/transactions")
def create_transaction(transaction: Transaction):
    entry = ledger.get(transaction.account_id)
    if entry is None:
        raise HTTPException(404, "Account not found")
    entry["history"].append(transaction)
    logger.info("transaction created")
    return {"transaction_id": transaction.transaction_id}


@app.get("/accounts")
def dashboard(x_user_id: str = Header()):
    result = []
    for entry in ledger.values():
        a = entry["account"]
        if a.owner_id == x_user_id:
            result.append({
                "account_id": a.account_id,
                "bank_name": a.bank_name,
                "account_label": a.account_label,
                "currency": a.currency,
                "balance": a.balance,
            })
    logger.info("dashboard opened")
    return {"accounts": result}


@app.get("/accounts/{account_id}/transactions")
def history(account_id: str, x_user_id: str = Header()):
    items = entry_for(account_id, x_user_id)["history"]
    logger.info("history opened")
    return {"transactions": [
        {
            "transaction_id": t.transaction_id,
            "posted_at": t.posted_at,
            "merchant": t.merchant,
            "amount": t.amount,
            "currency": t.currency,
        }
        for t in items
    ]}


@app.get("/sharing/preferences")
def read_choice(x_user_id: str = Header()):
    return {"offers_enabled": choices.get(x_user_id) is True}


@app.put("/sharing/preferences")
def write_choice(choice: Choice, x_user_id: str = Header()):
    choices[x_user_id] = choice.offers_enabled
    logger.info("choice saved")
    return {"offers_enabled": choice.offers_enabled}


@app.post("/accounts/{account_id}/offers")
def offer(account_id: str, request: Offer, x_user_id: str = Header()):
    a = entry_for(account_id, x_user_id)["account"]
    if choices.get(x_user_id) is True:
        integrations.share_with_partner(
            request.partner, {"bank_name": a.bank_name, "currency": a.currency}
        )
        shared = True
    else:
        shared = False
    logger.info("offer processed")
    return {"shared": shared}
