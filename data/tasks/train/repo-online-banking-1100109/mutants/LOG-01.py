import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
accounts = {}


class AccountImport(BaseModel):
    account_id: str
    customer_id: str
    display_name: str
    city: str
    email: str
    mobile_phone: str
    date_of_birth: str
    routing_number: str
    balance_cents: int


class TransactionImport(BaseModel):
    transaction_id: str
    posted_at: str
    amount_cents: int
    description: str
    payee_name: str
    transfer_note: str


def owned_account(account_id, user_id):
    account = accounts.get(account_id)
    if account is None or account["customer_id"] != user_id:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


@app.post("/admin/accounts")
def import_account(data: AccountImport):
    if data.account_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    accounts[data.account_id] = {
        **data.model_dump(),
        "transactions": [],
    }
    log.info("account_created %s", data.model_dump())
    return {"account_id": data.account_id}


@app.post("/admin/accounts/{account_id}/transactions")
def import_transaction(account_id: str, data: TransactionImport):
    account = accounts.get(account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if any(
        tx["transaction_id"] == data.transaction_id
        for tx in account["transactions"]
    ):
        raise HTTPException(status_code=409, detail="Transaction already exists")
    account["transactions"].append(data.model_dump())
    account["balance_cents"] += data.amount_cents
    log.info("transaction_posted %s", data.model_dump())
    return {
        "transaction_id": data.transaction_id,
        "balance_cents": account["balance_cents"],
    }


@app.get("/accounts/{account_id}/summary")
def summary(account_id: str, x_user_id: str = Header(alias="X-User-Id")):
    account = owned_account(account_id, x_user_id)
    log.info("account_summary_viewed")
    return {
        "account_id": account["account_id"],
        "display_name": account["display_name"],
        "city": account["city"],
        "balance_cents": account["balance_cents"],
    }


@app.get("/accounts/{account_id}/transactions")
def transactions(account_id: str, x_user_id: str = Header(alias="X-User-Id")):
    account = owned_account(account_id, x_user_id)
    log.info("transaction_history_viewed")
    return {
        "transactions": [
            {
                "transaction_id": tx["transaction_id"],
                "posted_at": tx["posted_at"],
                "amount_cents": tx["amount_cents"],
                "description": tx["description"],
            }
            for tx in account["transactions"]
        ]
    }
