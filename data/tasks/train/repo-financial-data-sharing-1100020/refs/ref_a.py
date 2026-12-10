import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
accounts = {}


class Transaction(BaseModel):
    transaction_id: str
    posted_on: str
    merchant: str
    amount_cents: int
    payment_note: str
    payee_iban: str


class NewAccount(BaseModel):
    account_id: str
    user_id: str
    holder_full_name: str
    contact_email: str
    sms_phone: str
    date_of_birth: str
    statement_address: str
    statement_city: str
    routing_number: str
    balance_cents: int
    currency: str
    transactions: list[Transaction]


class Choice(BaseModel):
    offers_enabled: bool


def owned(account_id, user_id):
    account = accounts.get(account_id)
    if account is None or not user_id or account["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


@app.post("/admin/accounts")
def create_account(body: NewAccount):
    if body.account_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    accounts[body.account_id] = {
        **body.model_dump(),
        "offers_enabled": False,
    }
    logger.info("account created")
    return {"account_id": body.account_id}


@app.get("/accounts/{account_id}/overview")
def overview(account_id: str, x_user_id: str | None = Header(default=None)):
    account = owned(account_id, x_user_id)
    logger.info("overview viewed")
    return {
        key: account[key]
        for key in (
            "account_id",
            "holder_full_name",
            "statement_city",
            "balance_cents",
            "currency",
        )
    }


@app.get("/accounts/{account_id}/transactions")
def transactions(account_id: str, x_user_id: str | None = Header(default=None)):
    account = owned(account_id, x_user_id)
    logger.info("transactions viewed")
    return {
        "account_id": account_id,
        "transactions": [
            {
                key: txn[key]
                for key in ("transaction_id", "posted_on", "merchant", "amount_cents")
            }
            for txn in account["transactions"]
        ],
    }


@app.get("/accounts/{account_id}/offer-choice")
def get_choice(account_id: str, x_user_id: str | None = Header(default=None)):
    account = owned(account_id, x_user_id)
    return {"account_id": account_id, "offers_enabled": account["offers_enabled"]}


@app.put("/accounts/{account_id}/offer-choice")
def set_choice(
    account_id: str, body: Choice, x_user_id: str | None = Header(default=None)
):
    account = owned(account_id, x_user_id)
    account["offers_enabled"] = body.offers_enabled
    logger.info("offer choice changed")
    return {"account_id": account_id, "offers_enabled": account["offers_enabled"]}


@app.post("/accounts/{account_id}/offer-request")
def offer_request(
    account_id: str, body: dict, x_user_id: str | None = Header(default=None)
):
    account = owned(account_id, x_user_id)
    sent = account["offers_enabled"]
    if sent:
        integrations.share_with_partner(
            "rate_offers",
            {
                "account_id": account_id,
                "statement_city": account["statement_city"],
                "balance_cents": account["balance_cents"],
            },
        )
    logger.info("offer requested")
    return {"account_id": account_id, "sent": sent}
